# Copyright 2026 Maik Knof
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Exchange payloads between independent C++ and Python processes."""

from array import array
from collections import deque
import os
from pathlib import Path
import queue
import subprocess
import threading
import time
import uuid

import pytest
import rclpy
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from shm_transport_interfaces.msg import ShmPayload
from shm_transport_py import (make_metadata_qos, RingBufferOptions, ShmFrameInvalid,
                              ShmHandle, ShmPublisher, ShmRingBuffer, ShmSubscriber)


class Peer:
    """Own a C++ peer, its output collector, and bounded control exchanges."""

    def __init__(self, mode, topic=None):
        executable = Path(os.environ['SHM_TRANSPORT_TEST_PEER'])
        assert executable.is_file(), f'C++ peer is missing: {executable}'
        command = [str(executable), mode] + ([topic] if topic else [])
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                        text=True, bufsize=1)
        self.lines = queue.Queue()
        self.log = deque(maxlen=30)
        self.collector = threading.Thread(target=self._collect, daemon=True)
        self.collector.start()
        try:
            self.wait_for('READY')
        except BaseException:
            self.close()
            raise

    def _collect(self):
        for line in self.process.stdout:
            self.lines.put(line.rstrip())
        self.lines.put(None)

    def wait_for(self, prefix):
        deadline = time.monotonic() + 12
        while True:
            try:
                line = self.lines.get(timeout=max(0.001, deadline - time.monotonic()))
            except queue.Empty as error:
                raise AssertionError(
                    f'Peer timeout waiting for {prefix}: {list(self.log)}') from error
            if line is None:
                raise AssertionError(f'Peer exited waiting for {prefix}: {list(self.log)}')
            self.log.append(line)
            if line.startswith(prefix) or line.startswith('ERROR '):
                return line
            if time.monotonic() >= deadline:
                raise AssertionError(f'Peer timeout: {list(self.log)}')

    def request(self, command, response='OK '):
        self.process.stdin.write(command + '\n')
        self.process.stdin.flush()
        return self.wait_for(response)

    def write(self, data):
        line = self.request('WRITE ' + (bytes(data).hex() or '-'))
        assert line.startswith('OK '), line
        _, name, index, sequence, offset, size = line.split()
        return ShmPayload(shm_name=name, slot_index=int(index), sequence=int(sequence),
                          payload_offset=int(offset), payload_size=int(size))

    def read(self, descriptor):
        line = self.request(f'READ {descriptor.shm_name} {descriptor.slot_index} '
                            f'{descriptor.sequence} {descriptor.payload_offset} '
                            f'{descriptor.payload_size}', 'DATA ')
        if line.startswith('ERROR '):
            raise ShmFrameInvalid(line)
        return decode_data(line)

    def close(self):
        if self.process.poll() is None:
            try:
                self.process.stdin.write('QUIT\n')
                self.process.stdin.flush()
            except BrokenPipeError:
                pass
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.collector.join(timeout=2)
        self.process.stdin.close()
        self.process.stdout.close()
        assert self.process.returncode == 0, list(self.log)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def decode_data(line):
    assert line.startswith('DATA '), line
    data = line[5:]
    return b'' if data == '-' else bytes.fromhex(data)


@pytest.fixture
def ros_node():
    context = Context()
    rclpy.init(context=context)
    node = Node('shm_python_peer_' + uuid.uuid4().hex[:8], context=context)
    executor = SingleThreadedExecutor(context=context)
    executor.add_node(node)
    try:
        yield node, executor
    finally:
        executor.shutdown()
        node.destroy_node()
        context.shutdown()


def test_cpp_writer_to_python_reader_retention_and_resize():
    with Peer('writer') as peer, ShmHandle() as reader:
        data = bytes(range(256))
        first = peer.write(data)
        assert reader.copy_payload(first) == data
        assert reader.copy_payload(peer.write(b'')) == b''
        peer.write(b'third')
        fourth = peer.write(b'fourth')
        with pytest.raises(ShmFrameInvalid):
            reader.copy_payload(first)
        assert reader.copy_payload(fourth) == b'fourth'
        larger = bytes(range(256)) * 8
        resized = peer.write(larger)
        assert resized.shm_name != first.shm_name
        assert reader.copy_payload(resized) == larger


def test_python_writer_to_cpp_reader_all_bytes_and_resize():
    options = RingBufferOptions(slot_count=3, allow_resize=True)
    with Peer('reader') as peer, ShmRingBuffer(options) as writer:
        first = writer.write(bytes(range(256)))
        assert peer.read(first) == bytes(range(256))
        assert peer.read(writer.write(b'')) == b''
        assert peer.read(writer.write(array('b', [-128, -1, 0, 127]))) == bytes([128, 255, 0, 127])
        fourth = writer.write(b'fourth')
        with pytest.raises(ShmFrameInvalid):
            peer.read(first)
        assert peer.read(fourth) == b'fourth'
        data = bytes(range(256)) * 8
        resized = writer.write(data)
        assert resized.shm_name != first.shm_name
        assert peer.read(resized) == data


def test_cpp_writer_restart_invalidates_the_cached_identity():
    with ShmHandle() as reader:
        with Peer('writer') as first_peer:
            first = first_peer.write(b'old')
            assert reader.copy_payload(first) == b'old'
        with Peer('writer') as next_peer:
            latest = next_peer.write(b'new')
            assert latest.sequence == first.sequence
            assert latest.shm_name != first.shm_name
            assert reader.copy_payload(latest) == b'new'
            with pytest.raises(ShmFrameInvalid):
                reader.copy_payload(first)


def test_python_writer_restart_invalidates_the_cached_identity():
    with Peer('reader') as peer:
        with ShmRingBuffer() as first_writer:
            first = first_writer.write(b'old')
            assert peer.read(first) == b'old'
        with ShmRingBuffer() as next_writer:
            latest = next_writer.write(b'new')
            assert latest.sequence == first.sequence
            assert latest.shm_name != first.shm_name
            assert peer.read(latest) == b'new'
            with pytest.raises(ShmFrameInvalid):
                peer.read(first)


def test_cpp_publisher_to_late_python_subscriber(ros_node):
    node, executor = ros_node
    topic = '/shm_interop/cpp_to_python_' + uuid.uuid4().hex
    data = bytes(range(256)) * 4
    received = []
    with Peer('ros_publisher', topic) as peer:
        descriptor = peer.write(data)
        with ShmSubscriber(node, topic, lambda *args: received.append(args),
                           qos_profile=make_metadata_qos(True, True)) as subscriber:
            deadline = time.monotonic() + 8
            while not received and time.monotonic() < deadline:
                executor.spin_once(timeout_sec=0.05)
            assert received, 'Late Python subscriber did not receive the retained descriptor'
            assert received[0][0] == data
            assert received[0][1] == descriptor
            assert subscriber.received_count == 1


def test_python_publisher_to_late_cpp_subscriber(ros_node):
    node, _ = ros_node
    topic = '/shm_interop/python_to_cpp_' + uuid.uuid4().hex
    data = bytes(range(256)) * 4
    with ShmPublisher(node, topic, qos_profile=make_metadata_qos(True, True)) as publisher:
        publisher.publish(data)
        with Peer('ros_subscriber', topic) as peer:
            assert decode_data(peer.wait_for('DATA ')) == data


def test_python_writes_and_cpp_copies_concurrently():
    options = RingBufferOptions(slot_count=1, slot_size_bytes=65536)
    with ShmRingBuffer(options) as writer, Peer('reader') as peer:
        latest = [writer.write(bytes(65536))]
        guard = threading.Lock()
        done = threading.Event()

        def publish():
            try:
                for value in range(1, 200):
                    descriptor = writer.write(bytes([value]) * 65536)
                    with guard:
                        latest[0] = descriptor
                    time.sleep(0.0005)
            finally:
                done.set()

        thread = threading.Thread(target=publish)
        thread.start()
        accepted = 0
        try:
            while not done.is_set():
                with guard:
                    descriptor = latest[0]
                try:
                    data = peer.read(descriptor)
                except ShmFrameInvalid:
                    continue
                expected = descriptor.sequence // 2 - 1
                assert data == bytes([expected]) * 65536
                accepted += 1
        finally:
            thread.join(timeout=5)
        assert not thread.is_alive(), 'Writer did not finish'
        assert accepted > 0, 'No snapshot was accepted during concurrent publication'
        assert peer.read(latest[0]) == bytes([199]) * 65536


@pytest.mark.parametrize('backend', ['cpp', 'python'])
def test_writer_progresses_while_a_reader_is_paused(backend, monkeypatch):
    import importlib
    from contextlib import ExitStack

    reader_module = importlib.import_module('shm_transport_py.shm_handle')
    original_slot = reader_module.SLOT
    entered = threading.Event()
    resume = threading.Event()
    published = threading.Event()
    copied, descriptors, errors = [], [], []

    class PausingSlot:
        size = original_slot.size

        @staticmethod
        def unpack_from(*args):
            snapshot = original_slot.unpack_from(*args)
            if not entered.is_set():
                entered.set()
                if not resume.wait(timeout=10):
                    raise RuntimeError('Reader was not resumed')
            return snapshot

    with ExitStack() as stack:
        writer = stack.enter_context(Peer('writer') if backend == 'cpp' else ShmRingBuffer(
            RingBufferOptions(slot_count=3, slot_size_bytes=5)))
        reader = stack.enter_context(ShmHandle())
        first = writer.write(b'first')
        assert reader.copy_payload(first) == b'first'
        monkeypatch.setattr(reader_module, 'SLOT', PausingSlot)

        def copy_snapshot():
            try:
                copied.append(reader.copy_payload(first))
            except Exception as error:
                errors.append(error)

        def publish_next():
            try:
                descriptors.append(writer.write(b'other'))
            except Exception as error:
                errors.append(error)
            finally:
                published.set()

        copy_thread = threading.Thread(target=copy_snapshot)
        write_thread = threading.Thread(target=publish_next)
        copy_thread.start()
        try:
            assert entered.wait(timeout=3), 'Reader did not reach its snapshot check'
            write_thread.start()
            progressed = published.wait(timeout=2)
        finally:
            resume.set()
            copy_thread.join(timeout=5)
            if write_thread.ident is not None:
                write_thread.join(timeout=5)
        assert not copy_thread.is_alive() and not write_thread.is_alive()
        assert not errors, errors
        assert progressed, 'Writer waited for a reader of another slot'
        assert copied == [b'first']
        assert reader.copy_payload(descriptors[0]) == b'other'
