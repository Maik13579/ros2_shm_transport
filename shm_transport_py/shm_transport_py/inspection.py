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

"""Inspect validated immutable allocation headers without copying payloads."""

from dataclasses import dataclass

from shm_transport_py._mapping import MappedRegion
from shm_transport_py.layout import VERSION


@dataclass(frozen=True)
class AllocationInfo:
    """Dimensions of an allocation observed through a read-only mapping."""

    name: str
    protocol_version: int
    slot_count: int
    slot_size_bytes: int
    total_size_bytes: int


def inspect_allocation(name):
    """Read and validate an allocation header; never copy slots or unlink the object."""
    region = MappedRegion.open(name)
    try:
        layout = region.layout
        return AllocationInfo(name, VERSION, layout.slot_count, layout.slot_size,
                              layout.total_size)
    finally:
        region.close()
