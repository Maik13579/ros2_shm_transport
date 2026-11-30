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

"""Configurable, single-owner shared-memory payload ring."""

from dataclasses import dataclass
import fcntl
import threading

from shm_transport_interfaces.msg import ShmPayload
from shm_transport_py._mapping import file_lock, MappedRegion, validate_prefix
from shm_transport_py.layout import HEADER, make_layout, SLOT


@dataclass(frozen=True)
class RingBufferOptions:
    """Allocation settings shared with the C++ API."""

    slot_count: int = 8
    slot_size_bytes: int = 0
    allow_resize: bool = False
    name_prefix: str = 'ros2_shm'

    def __post_init__(self):
        validate_prefix(self.name_prefix)
        if (not isinstance(self.slot_size_bytes, int) or isinstance(self.slot_size_bytes, bool) or
                self.slot_size_bytes < 0):
            raise ValueError('slot_size_bytes must be a nonnegative integer')
        make_layout(self.slot_count, max(1, self.slot_size_bytes))


class ShmRingBuffer:
    """Copy payloads into reusable slots; allocate a unique object on every resize."""

    def __init__(self, options=None):
        self._options = options or RingBufferOptions()
        self._region = None
        self._next_slot = 0
        self._next_sequence = 2
        self._lock = threading.RLock()

    @property
    def options(self):
        """Return the immutable allocation settings selected at construction."""
        return self._options

    @property
    def name(self):
        with self._lock:
            return self._region.name if self._region else ''

    @property
    def is_open(self):
        with self._lock:
            return self._region is not None

    @property
    def slot_size(self):
        with self._lock:
            return self._region.layout.slot_size if self._region else 0

    @property
    def total_size(self):
        with self._lock:
            return self._region.layout.total_size if self._region else 0

    def write(self, data):
        """Write a contiguous buffer-protocol object and return its descriptor."""
        view = memoryview(data).cast('B')
        size = len(view)
        with self._lock:
            capacity = self.slot_size if self._region else self.options.slot_size_bytes
            if size > capacity and capacity and not self.options.allow_resize:
                raise ValueError('payload exceeds slot capacity and resizing is disabled')
            if (self._region is None or size > capacity or
                    self._next_sequence > (1 << 64) - 3):
                layout = make_layout(self.options.slot_count, max(1, capacity, size))
                replacement = MappedRegion.create(self.options.name_prefix, layout)
                previous, self._region = self._region, replacement
                if previous:
                    previous.close()
                self._next_slot, self._next_sequence = 0, 2
            region = self._region
            slot_offset = HEADER.size + self._next_slot * SLOT.size
            payload_offset = (region.layout.payload_base_offset +
                              self._next_slot * region.layout.slot_size)
            with file_lock(region.fd, fcntl.LOCK_EX):
                SLOT.pack_into(region.mapping, slot_offset, self._next_sequence | 1, size, 0, 0)
                region.mapping[payload_offset:payload_offset + size] = view
                SLOT.pack_into(region.mapping, slot_offset, self._next_sequence, size, 0, 0)
            descriptor = ShmPayload(shm_name=region.name, slot_index=self._next_slot,
                                    sequence=self._next_sequence, payload_offset=payload_offset,
                                    payload_size=size)
            self._next_slot = (self._next_slot + 1) % self.options.slot_count
            self._next_sequence += 2
            return descriptor

    def close(self):
        """Unlink and release the current allocation; later writes allocate anew."""
        with self._lock:
            if self._region:
                self._region.close()
                self._region = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
