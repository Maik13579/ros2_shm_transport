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

"""Validate metrics, failed reads, allocation changes, and bounded mapping lifetimes."""

from contextlib import ExitStack

import pytest
from shm_transport_cli.reader import CACHE_SIZE, Measurements, Reader, Sample
from shm_transport_interfaces.msg import ShmPayload, ShmTransportStatus
from shm_transport_py import inspect_allocation, RingBufferOptions, ShmRingBuffer


def test_rejected_snapshot_does_not_prevent_later_delivery():
    with ShmRingBuffer(RingBufferOptions(slot_count=1)) as writer:
        stale = writer.write(b'old')
        latest = writer.write(b'new')
        reader = Reader()
        try:
            assert not reader.receive(stale).usable
            assert reader.receive(latest).data == b'new'
            report = reader.measurements.report()
            assert report['metadata_messages'] == 2
            assert report['validated_snapshots'] == 1
            assert report['rejected_reads'] == 1
            assert report['payload_bytes'] == 3
            assert 'stale' in report['last_error']
        finally:
            reader.close()
        assert inspect_allocation(latest.shm_name).slot_count == 1


def test_custom_metadata_and_header_only_inspection():
    with ShmRingBuffer(RingBufferOptions(slot_count=1)) as writer:
        metadata = ShmTransportStatus()
        metadata.message = 'application metadata'
        metadata.payload = writer.write(b'old')
        writer.write(b'new')
        reader = Reader('inspect')
        sample = reader.receive(metadata)
        assert sample.usable
        assert sample.data is None
        assert sample.allocation.name == metadata.payload.shm_name
        assert reader.measurements.report()['validated_snapshots'] is None
        reader.close()


@pytest.mark.parametrize('mode,usable', [('metadata', True), ('inspect', False), ('read', False)])
def test_metadata_only_does_not_access_unavailable_allocations(mode, usable):
    reader = Reader(mode)
    try:
        sample = reader.receive(ShmPayload(shm_name='/shm_cli_missing_allocation'))
        assert sample.usable == usable
        assert reader.measurements.metadata_count == 1
        if mode != 'read':
            assert reader.measurements.report()['allocations'][0]['validated_snapshots'] is None
    finally:
        reader.close()


def test_resize_and_multiple_writers_have_independent_mappings_and_owned_bytes():
    options = RingBufferOptions(slot_count=2, allow_resize=True)
    with ShmRingBuffer(options) as first, ShmRingBuffer(options) as second:
        reader = Reader()
        try:
            one = reader.receive(first.write(b'a'))
            two = reader.receive(second.write(b'bc'))
            resized = reader.receive(first.write(b'larger'))
            assert one.data == b'a'
            assert two.data == b'bc'
            assert resized.data == b'larger'
            assert len(reader.handles) == 3
            assert len(reader.measurements.allocations) == 3
            assert reader.measurements.payload_bytes == 9
        finally:
            reader.close()
        assert one.data == b'a'


def test_mapping_and_statistics_caches_evict_without_unlinking_writers():
    with ExitStack() as stack:
        reader = Reader()
        writers = [stack.enter_context(ShmRingBuffer()) for _ in range(CACHE_SIZE + 2)]
        descriptors = [writer.write(b'x') for writer in writers]
        first_handle = None
        try:
            for descriptor in descriptors:
                assert reader.receive(descriptor).data == b'x'
                if first_handle is None:
                    first_handle = reader.handles[descriptor.shm_name]
            assert not first_handle.is_open
            assert len(reader.handles) == CACHE_SIZE
            assert len(reader.measurements.allocations) == CACHE_SIZE
            assert reader.measurements.metadata_count == CACHE_SIZE + 2
            for descriptor in descriptors:
                assert inspect_allocation(descriptor.shm_name).slot_count == 8
        finally:
            reader.close()
        assert not reader.handles


def test_rates_and_bandwidth_are_based_on_observed_messages(monkeypatch):
    monkeypatch.setattr('shm_transport_cli.reader.time.monotonic', lambda: 100.0)
    measurements = Measurements('read')
    descriptor = ShmPayload(shm_name='/sample', payload_size=4)
    measurements.observe(Sample(descriptor, descriptor, 100.0, data=b'data', copy_ns=1000))
    measurements.observe(Sample(descriptor, descriptor, 102.0, data=b'data', copy_ns=3000))
    monkeypatch.setattr('shm_transport_cli.reader.time.monotonic', lambda: 104.0)
    report = measurements.report()
    assert report['metadata_hz'] == 0.5
    assert report['validated_hz'] == 0.5
    assert report['payload_bytes'] == 8
    assert report['payload_mib_per_second'] == 2 / (1024 * 1024)
    assert report['mean_copy_ms'] == 0.002


def test_empty_payload_is_a_valid_snapshot():
    with ShmRingBuffer() as writer:
        reader = Reader()
        try:
            sample = reader.receive(writer.write(b''))
            assert sample.usable
            assert sample.data == b''
            assert reader.measurements.valid_count == 1
            assert reader.measurements.payload_bytes == 0
        finally:
            reader.close()
