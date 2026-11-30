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

"""Wire-format constants and checked allocation dimensions."""

from dataclasses import dataclass
import struct
import sys

MAGIC = 0x004D485332534F52
VERSION = 1
HEADER = struct.Struct('<QIIIIQQQQQ')
SLOT = struct.Struct('<QQQQ')
MAX_SIZE = min(sys.maxsize, (1 << 63) - 1)


class ShmFrameInvalid(RuntimeError):
    """A stale, malformed, or unavailable snapshot was rejected."""


@dataclass(frozen=True)
class Layout:
    """Validated dimensions of one shared-memory allocation."""

    slot_count: int
    slot_size: int
    payload_base_offset: int
    total_size: int

    def pack(self):
        """Encode the fixed little-endian header."""
        return HEADER.pack(MAGIC, VERSION, HEADER.size, self.slot_count, SLOT.size,
                           self.slot_size, self.payload_base_offset, self.total_size, 0, 0)


def make_layout(slot_count: int, slot_size: int) -> Layout:
    """Check dimensions before truncation or mapping."""
    if (not isinstance(slot_count, int) or isinstance(slot_count, bool) or
            not 0 < slot_count < (1 << 32)):
        raise ValueError('slot_count must be a positive uint32')
    if (not isinstance(slot_size, int) or isinstance(slot_size, bool) or slot_size <= 0):
        raise ValueError('slot capacity must be a positive integer')
    base = HEADER.size + slot_count * SLOT.size
    if base > MAX_SIZE or slot_size > (MAX_SIZE - base) // slot_count:
        raise ValueError('shared-memory allocation exceeds the platform size limit')
    return Layout(slot_count, slot_size, base, base + slot_count * slot_size)


def read_layout(mapped) -> Layout:
    """Reject unsupported or inconsistent layouts before reading any slot."""
    if len(mapped) < HEADER.size:
        raise ShmFrameInvalid('shared-memory object is smaller than its header')
    values = HEADER.unpack_from(mapped)
    if values[:3] != (MAGIC, VERSION, HEADER.size) or values[4] != SLOT.size:
        raise ShmFrameInvalid('unsupported shared-memory layout')
    try:
        expected = make_layout(values[3], values[5])
    except ValueError as error:
        raise ShmFrameInvalid(str(error)) from error
    if (values[6] != expected.payload_base_offset or values[7] != expected.total_size or
            len(mapped) != expected.total_size):
        raise ShmFrameInvalid('shared-memory dimensions do not match the object size')
    return expected
