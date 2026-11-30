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

"""Read-only mappings and validated, owned payload copies."""

import threading

from shm_transport_py._mapping import MappedRegion
from shm_transport_py.layout import HEADER, ShmFrameInvalid, SLOT


class ShmHandle:
    """Cache one allocation and copy only the snapshot advertised by its descriptor."""

    def __init__(self):
        self._region = None
        self._lock = threading.RLock()

    @property
    def name(self):
        with self._lock:
            return self._region.name if self._region else ''

    @property
    def is_open(self):
        with self._lock:
            return self._region is not None

    def copy_payload(self, descriptor):
        """Return immutable bytes or raise ShmFrameInvalid for an unavailable snapshot."""
        with self._lock:
            if self._region is None or self._region.name != descriptor.shm_name:
                replacement = MappedRegion.open(descriptor.shm_name)
                previous, self._region = self._region, replacement
                if previous:
                    previous.close()
            region = self._region
            layout = region.layout
            index, sequence = descriptor.slot_index, descriptor.sequence
            size, offset = descriptor.payload_size, descriptor.payload_offset
            if (not 0 <= index < layout.slot_count or not 0 < sequence < (1 << 64) or
                    sequence % 2 or not 0 <= size <= layout.slot_size):
                raise ShmFrameInvalid('invalid slot, sequence, or payload size')
            expected = layout.payload_base_offset + index * layout.slot_size
            if offset != expected:
                raise ShmFrameInvalid('payload offset does not identify the advertised slot')
            slot_offset = HEADER.size + index * SLOT.size
            before = SLOT.unpack_from(region.mapping, slot_offset)
            if before[0] != sequence or before[0] % 2:
                raise ShmFrameInvalid('slot is being written or metadata is stale')
            data = bytes(region.mapping[offset:offset + size])
            after = SLOT.unpack_from(region.mapping, slot_offset)
            if before[:2] != after[:2] or after[0] % 2 or after[1] != size:
                raise ShmFrameInvalid('slot changed while payload was copied')
            return data

    def close(self):
        """Close the cached mapping without unlinking the publisher's allocation."""
        with self._lock:
            if self._region:
                self._region.close()
                self._region = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
