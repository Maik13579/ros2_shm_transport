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

"""Allocation inspection is independent of snapshot retention and reader ownership."""

from dataclasses import FrozenInstanceError
import os

import pytest
from shm_transport_py import (inspect_allocation, RingBufferOptions, ShmFrameInvalid,
                              ShmHandle, ShmRingBuffer)
from shm_transport_py._mapping import shared_memory_path


def test_inspection_returns_immutable_dimensions_without_unlinking():
    with ShmRingBuffer(RingBufferOptions(slot_count=3, slot_size_bytes=1024)) as writer:
        descriptor = writer.write(b'data')
        info = inspect_allocation(descriptor.shm_name)
        assert info.name == descriptor.shm_name
        assert info.protocol_version == 1
        assert info.slot_count == 3
        assert info.slot_size_bytes == 1024
        assert info.total_size_bytes == os.stat(shared_memory_path(info.name)).st_size
        with pytest.raises(FrozenInstanceError):
            info.slot_count = 4
        with ShmHandle() as reader:
            assert reader.copy_payload(descriptor) == b'data'


def test_header_inspection_does_not_validate_stale_slot_contents():
    with ShmRingBuffer(RingBufferOptions(slot_count=1)) as writer:
        stale = writer.write(b'old')
        writer.write(b'new')
        assert inspect_allocation(stale.shm_name).slot_count == 1
        with ShmHandle() as reader, pytest.raises(ShmFrameInvalid):
            reader.copy_payload(stale)
    with pytest.raises(ShmFrameInvalid):
        inspect_allocation(stale.shm_name)


@pytest.mark.parametrize('name', ['', '/../../etc/passwd', 'relative', '/a/b'])
def test_inspection_rejects_invalid_names(name):
    with pytest.raises(ShmFrameInvalid):
        inspect_allocation(name)


def test_inspection_rejects_unsupported_protocol():
    with ShmRingBuffer() as writer:
        descriptor = writer.write(b'x')
        with open(shared_memory_path(descriptor.shm_name), 'r+b') as segment:
            segment.write(b'badmagic')
        with pytest.raises(ShmFrameInvalid):
            inspect_allocation(descriptor.shm_name)
