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

"""Bounded reader mappings and measurements shared by diagnostic commands."""

from collections import OrderedDict
from dataclasses import asdict, dataclass
import time

from shm_transport_py import inspect_allocation, ShmFrameInvalid, ShmHandle
from shm_transport_py.metadata import payload_descriptor

CACHE_SIZE = 16


@dataclass
class Sample:
    metadata: object
    descriptor: object
    arrived: float
    data: object = None
    allocation: object = None
    error: str = ''
    copy_ns: int = 0

    @property
    def usable(self):
        return not self.error


class Measurements:
    """Count this reader's observations, retaining a bounded allocation history."""

    def __init__(self, mode):
        self.mode = mode
        self.started = time.monotonic()
        self.first = None
        self.last = None
        self.first_valid = None
        self.last_valid = None
        self.metadata_count = 0
        self.valid_count = 0
        self.rejected_count = 0
        self.payload_bytes = 0
        self.copy_ns = 0
        self.last_error = ''
        self.allocations = OrderedDict()

    def observe(self, sample):
        self.metadata_count += 1
        self.first = sample.arrived if self.first is None else self.first
        self.last = sample.arrived
        if sample.error:
            self.rejected_count += 1
            self.last_error = sample.error
        elif sample.data is not None:
            self.valid_count += 1
            self.payload_bytes += len(sample.data)
            self.copy_ns += sample.copy_ns
            self.first_valid = sample.arrived if self.first_valid is None else self.first_valid
            self.last_valid = sample.arrived
        name = sample.descriptor.shm_name
        entry = self.allocations.pop(name, {
            'name': name, 'metadata_messages': 0,
            'validated_snapshots': 0, 'rejected_reads': 0})
        entry['metadata_messages'] += 1
        entry['sequence'] = sample.descriptor.sequence
        entry['payload_size_bytes'] = sample.descriptor.payload_size
        entry['validated_snapshots'] = (
            entry['validated_snapshots'] + int(sample.data is not None and sample.usable)
            if self.mode == 'read' else None)
        entry['rejected_reads'] += int(bool(sample.error))
        if sample.allocation is not None:
            entry['allocation'] = asdict(sample.allocation)
        if sample.error:
            entry['last_error'] = sample.error
        self.allocations[name] = entry
        if len(self.allocations) > CACHE_SIZE:
            self.allocations.popitem(last=False)

    @staticmethod
    def rate(count, first, last):
        return (count - 1) / (last - first) if count > 1 and last > first else None

    def report(self):
        elapsed = max(time.monotonic() - self.started, 1e-9)
        reading = self.mode == 'read'
        return {
            'observation_seconds': elapsed,
            'metadata_messages': self.metadata_count,
            'metadata_hz': self.rate(self.metadata_count, self.first, self.last),
            'validated_snapshots': self.valid_count if reading else None,
            'validated_hz': self.rate(self.valid_count, self.first_valid, self.last_valid),
            'rejected_reads': self.rejected_count,
            'payload_bytes': self.payload_bytes if reading else None,
            'payload_mib_per_second': (self.payload_bytes / elapsed / (1024 * 1024)
                                       if reading and self.metadata_count > 1 else None),
            'mean_copy_ms': self.copy_ns / self.valid_count / 1e6 if self.valid_count else None,
            'last_error': self.last_error or None,
            'allocations': list(self.allocations.values()),
        }


class Reader:
    """Use core readers for all protocol operations, including rejection diagnostics."""

    def __init__(self, mode='read'):
        self.mode = mode
        self.measurements = Measurements(mode)
        self.handles = OrderedDict()

    def receive(self, metadata):
        descriptor = payload_descriptor(metadata)
        sample = Sample(metadata, descriptor, time.monotonic())
        try:
            if self.mode == 'inspect':
                sample.allocation = inspect_allocation(descriptor.shm_name)
            elif self.mode == 'read':
                handle = self.handles.pop(descriptor.shm_name, None)
                if handle is None:
                    handle = ShmHandle()
                self.handles[descriptor.shm_name] = handle
                if len(self.handles) > CACHE_SIZE:
                    _, evicted = self.handles.popitem(last=False)
                    evicted.close()
                started = time.perf_counter_ns()
                sample.data = handle.copy_payload(descriptor)
                sample.copy_ns = time.perf_counter_ns() - started
        except ShmFrameInvalid as error:
            sample.error = str(error)
        self.measurements.observe(sample)
        return sample

    def close(self):
        for handle in self.handles.values():
            handle.close()
        self.handles.clear()
