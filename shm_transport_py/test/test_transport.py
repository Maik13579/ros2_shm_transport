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

"""Validate Python allocation, snapshot, and metadata endpoint contracts."""

from array import array
import copy
import os
from types import SimpleNamespace

import pytest
from rclpy.qos import DurabilityPolicy, ReliabilityPolicy
from shm_transport_interfaces.msg import ShmTransportStatus
from shm_transport_py import (make_metadata_qos, resolve_metadata_topic, RingBufferOptions,
                              ShmFrameInvalid, ShmHandle, ShmPublisher, ShmRingBuffer,
                              ShmSubscriber)
from shm_transport_py._mapping import shared_memory_path
from shm_transport_py.layout import HEADER


@pytest.mark.parametrize('options', [
    {'slot_count': 0}, {'slot_count': -1}, {'slot_count': 1 << 32},
    {'slot_count': 1.5}, {'slot_size_bytes': -1}, {'slot_size_bytes': 1 << 64},
    {'name_prefix': ''}, {'name_prefix': '../bad'}, {'name_prefix': 'x' * 81},
])
def test_invalid_configuration_is_rejected(options):
    with pytest.raises(ValueError):
        RingBufferOptions(**options)


def test_all_byte_values_and_signed_buffer_input():
    with ShmRingBuffer() as writer, ShmHandle() as reader:
        data = bytes(range(256))
        assert reader.copy_payload(writer.write(data)) == data
        signed = array('b', [-128, -1, 0, 127])
        assert reader.copy_payload(writer.write(signed)) == bytes([128, 255, 0, 127])


def test_empty_payload_and_copy_lifetime():
    with ShmRingBuffer() as writer, ShmHandle() as reader:
        assert reader.copy_payload(writer.write(b'')) == b''
        data = reader.copy_payload(writer.write(b'x'))
    assert data == b'x'


def test_allocation_options_cannot_change_after_construction():
    options = RingBufferOptions(slot_count=2, slot_size_bytes=4)
    with ShmRingBuffer(options) as writer, ShmHandle() as reader:
        descriptor = writer.write(b'data')
        with pytest.raises(AttributeError):
            writer.options = RingBufferOptions(slot_count=9)
        assert reader.copy_payload(descriptor) == b'data'
        assert writer.options == options


def test_ring_retention_and_wraparound():
    options = RingBufferOptions(slot_count=2, slot_size_bytes=4)
    with ShmRingBuffer(options) as writer, ShmHandle() as reader:
        first = writer.write(b'one')
        second = writer.write(b'two')
        assert reader.copy_payload(first) == b'one'
        third = writer.write(b'new')
        assert third.slot_index == 0
        assert third.sequence == 6
        with pytest.raises(ShmFrameInvalid):
            reader.copy_payload(first)
        assert reader.copy_payload(second) == b'two'
        assert reader.copy_payload(third) == b'new'


def test_oversized_write_preserves_the_current_snapshot():
    with ShmRingBuffer(RingBufferOptions(slot_size_bytes=2)) as writer, ShmHandle() as reader:
        descriptor = writer.write(b'ok')
        with pytest.raises(ValueError):
            writer.write(b'oversized')
        assert reader.copy_payload(descriptor) == b'ok'


def test_resize_and_reopen_change_allocation_identity():
    options = RingBufferOptions(slot_count=1, allow_resize=True)
    with ShmRingBuffer(options) as writer, ShmHandle() as reader:
        first = writer.write(b'a')
        assert reader.copy_payload(first) == b'a'
        second = writer.write(b'larger')
        assert second.shm_name != first.shm_name
        assert reader.copy_payload(second) == b'larger'
        assert not os.path.exists(shared_memory_path(first.shm_name))
        writer.close()
        third = writer.write(b'b')
        assert third.shm_name != second.shm_name
        assert reader.copy_payload(third) == b'b'


def test_close_unlinks_owned_allocation_and_is_idempotent():
    writer = ShmRingBuffer()
    descriptor = writer.write(b'payload')
    path = shared_memory_path(descriptor.shm_name)
    assert os.path.exists(path)
    writer.close()
    writer.close()
    assert not os.path.exists(path)
    with ShmHandle() as reader, pytest.raises(ShmFrameInvalid):
        reader.copy_payload(descriptor)


def test_reader_close_does_not_unlink_the_writer():
    with ShmRingBuffer() as writer:
        descriptor = writer.write(b'payload')
        reader = ShmHandle()
        assert reader.copy_payload(descriptor) == b'payload'
        reader.close()
        with ShmHandle() as another:
            assert another.copy_payload(descriptor) == b'payload'


@pytest.mark.parametrize('field,value', [
    ('slot_index', 9), ('sequence', 0), ('sequence', 3), ('sequence', 4),
    ('payload_size', 0), ('payload_size', 17), ('payload_offset', 0),
    ('payload_offset', (1 << 64) - 1), ('shm_name', '/../../etc/passwd'),
])
def test_forged_descriptor_is_rejected(field, value):
    with ShmRingBuffer(RingBufferOptions(slot_size_bytes=16)) as writer, ShmHandle() as reader:
        valid = writer.write(b'valid')
        invalid = copy.deepcopy(valid)
        setattr(invalid, field, value)
        with pytest.raises(ShmFrameInvalid):
            reader.copy_payload(invalid)
        assert reader.copy_payload(valid) == b'valid'


@pytest.mark.parametrize(
    'field,value',
    [(0, 0), (1, 99), (2, 0), (3, 0), (4, 0),
     (5, 0), (5, (1 << 64) - 1), (6, 0), (7, 0)],
)
def test_malformed_wire_header_is_rejected(field, value):
    with ShmRingBuffer() as writer, ShmHandle() as reader:
        descriptor = writer.write(b'data')
        fd = os.open(shared_memory_path(descriptor.shm_name), os.O_RDWR)
        try:
            values = list(HEADER.unpack(os.pread(fd, HEADER.size, 0)))
            values[field] = value
            os.pwrite(fd, HEADER.pack(*values), 0)
        finally:
            os.close(fd)
        with pytest.raises(ShmFrameInvalid):
            reader.copy_payload(descriptor)
        assert not reader.is_open


class FakeNode:
    def __init__(self):
        self.publisher = None
        self.subscription = None
        self.logs = []

    def create_publisher(self, msg_type, topic, qos):
        self.publisher = SimpleNamespace(messages=[], topic=topic, qos=qos)
        self.publisher.publish = lambda metadata: (
            self.publisher.messages.append(copy.deepcopy(metadata)))
        return self.publisher

    def destroy_publisher(self, publisher):
        assert publisher is self.publisher

    def create_subscription(self, msg_type, topic, callback, qos, **kwargs):
        self.subscription = SimpleNamespace(topic=topic, callback=callback, qos=qos, options=kwargs)
        return self.subscription

    def destroy_subscription(self, subscription):
        assert subscription is self.subscription

    def get_logger(self):
        return SimpleNamespace(debug=self.logs.append)


def test_application_metadata_and_payload_are_delivered_together():
    node = FakeNode()
    qos = make_metadata_qos(reliable=True, transient_local=True)
    received = []
    with ShmPublisher(node, '/sample', ShmTransportStatus, qos_profile=qos) as publisher:
        with ShmSubscriber(node, '/sample', lambda *args: received.append(args),
                           ShmTransportStatus, qos_profile=qos) as subscriber:
            metadata = ShmTransportStatus(message='application metadata')
            publisher.publish(b'hello', metadata)
            node.subscription.callback(node.publisher.messages[-1])
            assert received[0][0] == b'hello'
            assert received[0][1].message == 'application metadata'
            assert subscriber.received_count == 1
            assert subscriber.rejected_count == 0
            assert publisher.published_count == 1
            assert publisher.is_open
            assert publisher.shm_name == metadata.payload.shm_name
            assert publisher.slot_count == 8
            assert publisher.slot_size == 5
            assert publisher.total_size > 8 * 5
            assert node.publisher.topic == '/sample/_shm'
            assert node.publisher.qos.durability == DurabilityPolicy.TRANSIENT_LOCAL


def test_stale_callback_drops_snapshot_and_close_disables_delivery():
    node = FakeNode()
    received = []
    options = RingBufferOptions(slot_count=1, slot_size_bytes=16)
    with ShmPublisher(node, '/sample', options=options) as publisher:
        with ShmSubscriber(node, '/sample', lambda *args: received.append(args)) as subscriber:
            publisher.publish(b'old')
            stale = node.publisher.messages[-1]
            publisher.publish(b'new')
            latest = node.publisher.messages[-1]
            node.subscription.callback(stale)
            assert not received
            assert subscriber.rejected_count == 1
            node.subscription.callback(latest)
            assert received[0][0] == b'new'
            subscriber.close()
            node.subscription.callback(latest)
            assert len(received) == 1


def test_subscriber_can_close_from_its_callback():
    node = FakeNode()
    with ShmPublisher(node, '/sample') as publisher:
        subscriber = ShmSubscriber(node, '/sample', lambda *_: subscriber.close())
        publisher.publish(b'last')
        node.subscription.callback(node.publisher.messages[-1])
        assert subscriber.subscription is None


def test_application_callback_exceptions_propagate():
    node = FakeNode()

    def fail(*_):
        raise RuntimeError('application failure')

    with ShmPublisher(node, '/sample') as publisher:
        with ShmSubscriber(node, '/sample', fail):
            publisher.publish(b'data')
            with pytest.raises(RuntimeError, match='application failure'):
                node.subscription.callback(node.publisher.messages[-1])


def test_publisher_rejects_writes_after_close():
    publisher = ShmPublisher(FakeNode(), '/sample')
    publisher.close()
    assert not publisher.is_open
    assert publisher.shm_name == ''
    assert publisher.slot_size == 0
    assert publisher.total_size == 0
    with pytest.raises(RuntimeError, match='closed'):
        publisher.publish(b'data')


def test_topic_and_qos_conventions():
    assert resolve_metadata_topic('/sample/') == '/sample/_shm'
    assert resolve_metadata_topic('/sample/_shm') == '/sample/_shm'
    with pytest.raises(ValueError):
        resolve_metadata_topic('/')
    with pytest.raises(ValueError):
        make_metadata_qos(depth=0)
    qos = make_metadata_qos(reliable=True, transient_local=True, depth=3)
    assert qos.depth == 3
    assert qos.reliability == ReliabilityPolicy.RELIABLE
    assert qos.durability == DurabilityPolicy.TRANSIENT_LOCAL


def test_snapshot_changed_during_copy_is_rejected(monkeypatch):
    import importlib

    reader_module = importlib.import_module('shm_transport_py.shm_handle')
    original_slot = reader_module.SLOT
    with ShmRingBuffer() as writer, ShmHandle() as reader:
        descriptor = writer.write(b'snapshot')
        fd = os.open(shared_memory_path(descriptor.shm_name), os.O_RDWR)

        class ChangedSlot:
            size = original_slot.size
            reads = 0

            @classmethod
            def unpack_from(cls, *args):
                cls.reads += 1
                if cls.reads == 2:
                    sequence = (descriptor.sequence + 2).to_bytes(8, byteorder='little')
                    os.pwrite(fd, sequence, HEADER.size)
                return original_slot.unpack_from(*args)

        monkeypatch.setattr(reader_module, 'SLOT', ChangedSlot)
        try:
            with pytest.raises(ShmFrameInvalid, match='slot changed'):
                reader.copy_payload(descriptor)
        finally:
            os.close(fd)
