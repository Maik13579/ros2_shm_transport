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

"""Run the installed ros2 command against live C++ and Python publishers."""

from contextlib import contextmanager
import hashlib
from pathlib import Path
import signal
import subprocess
import threading
import time
import uuid

import pytest
import rclpy
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node
from shm_transport_interfaces.msg import ShmPayload, ShmTransportStatus
from shm_transport_py import (inspect_allocation, make_metadata_qos, RingBufferOptions,
                              ShmPublisher, ShmRingBuffer)
from test_interop import Peer
import yaml


@pytest.fixture
def ros():
    context = Context()
    rclpy.init(context=context)
    node = Node('shm_cli_test_' + uuid.uuid4().hex[:8], context=context)
    executor = SingleThreadedExecutor(context=context)
    executor.add_node(node)
    thread = threading.Thread(target=executor.spin, daemon=True)
    thread.start()
    try:
        yield node, '/shm_cli_test/t_' + uuid.uuid4().hex
    finally:
        executor.shutdown()
        thread.join(timeout=5)
        node.destroy_node()
        context.shutdown()


def command(*args, expected=0):
    result = subprocess.run(['ros2', 'shm_topic', *args], text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
    assert result.returncode == expected, (result.stdout, result.stderr, result.returncode)
    return result


def documents(result):
    return list(yaml.safe_load_all(result.stdout))


@contextmanager
def stream(node, publish):
    lock = threading.Lock()
    active = True

    def tick():
        with lock:
            if active:
                publish()

    timer = node.create_timer(0.02, tick)
    try:
        yield
    finally:
        with lock:
            active = False
        node.destroy_timer(timer)


def test_registered_command_and_cpp_publisher(ros, tmp_path):
    _, topic = ros
    help_text = command('--help').stdout
    assert all(verb in help_text for verb in ('list', 'info', 'echo', 'hz', 'bw', 'check', 'dump'))
    with Peer('ros_publisher', topic) as peer:
        data = bytes(range(16))
        descriptor = peer.write(data)
        listing = command('list', '-t', '--discovery-time', '1.5')
        assert f'{topic}/_shm [shm_transport_interfaces/msg/ShmPayload]' in listing.stdout
        echoed = documents(command('echo', topic, '--once', '--format', 'bytes', '--timeout', '3'))
        assert echoed[0]['payload'] == list(data)
        assert echoed[0]['metadata']['shm_name'] == descriptor.shm_name
        info = documents(command('info', topic + '/_shm', '--count', '1', '--timeout', '3'))[0]
        assert info['selected_qos']['durability'] == 'transient_local'
        assert info['allocations'][0]['allocation']['slot_count'] == 3
        assert not info['snapshot_validated']
        checked = documents(command('check', topic, '--count', '1', '--timeout', '3'))[0]
        assert checked['validated_snapshots'] == 1
        assert checked['payload_bytes'] == len(data)
        prefix = tmp_path / 'cpp_frame'
        exported = documents(command('dump', topic, '--output', str(prefix), '--timeout', '3'))[0]
        assert Path(exported['payload_file']).read_bytes() == data
        metadata = yaml.safe_load(Path(exported['metadata_file']).read_text())
        assert metadata['sha256'] == hashlib.sha256(data).hexdigest()
        assert metadata['metadata']['sequence'] == descriptor.sequence
        assert inspect_allocation(descriptor.shm_name).slot_count == 3


def test_custom_metadata_type_is_loaded_without_application_adapters(ros):
    node, topic = ros
    with ShmPublisher(node, topic, ShmTransportStatus,
                      qos_profile=make_metadata_qos(True, True)) as publisher:
        metadata = ShmTransportStatus()
        metadata.header.frame_id = 'custom_frame'
        metadata.message = 'application layout'
        publisher.publish(b'\x00\x7f\xff', metadata)
        result = documents(command(
            'echo', topic, '--once', '--format', 'bytes', '--timeout', '3'))[0]
        assert result['metadata']['message'] == 'application layout'
        assert result['payload'] == [0, 127, 255]
        frame = documents(command('echo', topic, '--once', '--field',
                                  'metadata.header.frame_id', '--timeout', '3'))[0]
        assert frame == 'custom_frame'
        error = command('echo', topic, '--once', '--field', 'metadata.absent',
                        '--timeout', '3', expected=1)
        assert 'no field' in error.stderr
        assert inspect_allocation(publisher.shm_name).slot_count == 8


@pytest.mark.parametrize('verb,validate', [('hz', False), ('hz', True), ('bw', True)])
def test_rates_and_bandwidth_from_a_volatile_python_publisher(ros, verb, validate):
    node, topic = ros
    with ShmPublisher(node, topic, qos_profile=make_metadata_qos()) as publisher:
        with stream(node, lambda: publisher.publish(b'payload')):
            args = [verb, topic, '--count', '4', '--timeout', '3']
            if verb == 'hz' and validate:
                args.append('--validate')
            report = documents(command(*args))[-1]
        assert report['metadata_messages'] == 4
        assert report['metadata_hz'] > 0
        if validate:
            assert report['validated_snapshots'] == 4
            assert report['payload_bytes'] == 28
            assert report['payload_mib_per_second'] > 0
        else:
            assert report['validated_snapshots'] is None
            assert report['payload_bytes'] is None


def test_missing_allocation_and_metadata_only_mode(ros):
    node, topic = ros
    publisher = node.create_publisher(ShmPayload, topic + '/_shm', make_metadata_qos(True, True))
    try:
        publisher.publish(ShmPayload(shm_name='/missing_' + uuid.uuid4().hex))
        metadata_only = documents(command(
            'echo', topic, '--metadata-only', '--once', '--timeout', '3'))[0]
        assert 'payload' not in metadata_only
        checked = documents(command('check', topic, '--count', '1',
                                    '--timeout', '3', expected=1))[0]
        assert checked['rejected_reads'] == 1
        assert checked['validated_snapshots'] == 0
        assert 'cannot open' in checked['last_error']
    finally:
        node.destroy_publisher(publisher)


def test_stale_descriptor_is_rejected_but_info_can_inspect_its_header(ros):
    node, topic = ros
    publisher = node.create_publisher(ShmPayload, topic + '/_shm', make_metadata_qos(True, True))
    try:
        with ShmRingBuffer(RingBufferOptions(slot_count=1)) as writer:
            stale = writer.write(b'old')
            writer.write(b'new')
            publisher.publish(stale)
            checked = documents(command('check', topic, '--count', '1',
                                        '--timeout', '3', expected=1))[0]
            assert checked['rejected_reads'] == 1
            assert 'stale' in checked['last_error']
            info = documents(command('info', topic, '--count', '1', '--timeout', '3'))[0]
            assert info['allocations'][0]['allocation']['name'] == stale.shm_name
            assert not info['snapshot_validated']
    finally:
        node.destroy_publisher(publisher)


def test_multiple_publishers_and_mixed_qos_are_reported(ros):
    node, topic = ros
    with ShmPublisher(node, topic, qos_profile=make_metadata_qos(True, True)) as retained:
        with ShmPublisher(node, topic) as volatile:
            with stream(node, lambda: retained.publish(b'first')):
                with stream(node, lambda: volatile.publish(b'second')):
                    result = command('info', topic, '--duration', '0.3', '--timeout', '3')
                    report = documents(result)[0]
            assert len(report['publishers']) == 2
            assert report['selected_qos']['reliability'] == 'best_effort'
            assert report['selected_qos']['durability'] == 'volatile'
            names = {entry['name'] for entry in report['allocations']}
            assert {retained.shm_name, volatile.shm_name} <= names
            assert 'Mixed publisher durability' in result.stderr


def test_unknown_topic_has_bounded_failure(ros):
    _, topic = ros
    result = command('echo', topic, '--once', '--timeout', '0.2', expected=1)
    assert 'No SHM publisher discovered' in result.stderr


def test_interrupt_releases_reader_without_unlinking_the_publisher(ros):
    node, topic = ros
    with ShmPublisher(node, topic, qos_profile=make_metadata_qos(True, True)) as publisher:
        descriptor = publisher.publish(b'owned by publisher')
        process = subprocess.Popen(['ros2', 'shm_topic', 'echo', topic, '--timeout', '10'],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 6
            while publisher.publisher.get_subscription_count() == 0:
                assert process.poll() is None
                assert time.monotonic() < deadline
                time.sleep(0.01)
            process.send_signal(signal.SIGINT)
            stdout, stderr = process.communicate(timeout=5)
            assert process.returncode == 130, (stdout, stderr)
            assert inspect_allocation(descriptor.shm_name).slot_count == 8
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=5)
