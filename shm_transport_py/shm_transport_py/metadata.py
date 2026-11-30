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

"""Metadata topic and QoS conventions."""

from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from shm_transport_interfaces.msg import ShmPayload


def resolve_metadata_topic(topic):
    """Append /_shm to a base topic, accepting an explicit metadata topic."""
    normalized = topic.rstrip('/')
    if not normalized:
        raise ValueError('topic must not be empty')
    return normalized if normalized.endswith('/_shm') else normalized + '/_shm'


def make_metadata_qos(reliable=False, transient_local=False, depth=1):
    """Create KEEP_LAST QoS with explicit reliability and durability."""
    if not isinstance(depth, int) or isinstance(depth, bool) or depth <= 0:
        raise ValueError('metadata queue depth must be positive')
    return QoSProfile(history=HistoryPolicy.KEEP_LAST, depth=depth,
                      reliability=(ReliabilityPolicy.RELIABLE if reliable else
                                   ReliabilityPolicy.BEST_EFFORT),
                      durability=(DurabilityPolicy.TRANSIENT_LOCAL if transient_local else
                                  DurabilityPolicy.VOLATILE))


def payload_descriptor(metadata):
    """Get the shared descriptor from a direct or application metadata message."""
    descriptor = metadata if isinstance(metadata, ShmPayload) else metadata.payload
    if not isinstance(descriptor, ShmPayload):
        raise TypeError('metadata.payload must be a ShmPayload')
    return descriptor
