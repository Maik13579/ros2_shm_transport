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

"""Generic shared-memory transport for ROS 2 payloads."""

from shm_transport_py.inspection import AllocationInfo, inspect_allocation
from shm_transport_py.layout import ShmFrameInvalid
from shm_transport_py.metadata import make_metadata_qos, resolve_metadata_topic
from shm_transport_py.publisher import ShmPublisher
from shm_transport_py.ring_buffer import RingBufferOptions, ShmRingBuffer
from shm_transport_py.shm_handle import ShmHandle
from shm_transport_py.subscriber import ShmSubscriber

__all__ = ['AllocationInfo', 'inspect_allocation', 'RingBufferOptions', 'ShmFrameInvalid',
           'ShmHandle', 'ShmPublisher', 'ShmRingBuffer', 'ShmSubscriber',
           'make_metadata_qos', 'resolve_metadata_topic']
