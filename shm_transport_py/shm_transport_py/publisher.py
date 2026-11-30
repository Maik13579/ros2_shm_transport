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

"""ROS 2 metadata publication for generic payload bytes."""

import threading

from shm_transport_interfaces.msg import ShmPayload
from shm_transport_py.metadata import make_metadata_qos, payload_descriptor, resolve_metadata_topic
from shm_transport_py.ring_buffer import ShmRingBuffer


class ShmPublisher:
    """Publish bytes with a ShmPayload or a message containing a `payload` descriptor."""

    def __init__(self, node, topic, msg_type=ShmPayload, *, options=None, qos_profile=None):
        self._node = node
        self._msg_type = msg_type
        self._metadata_topic = resolve_metadata_topic(topic)
        self._ring = ShmRingBuffer(options)
        self._lock = threading.RLock()
        self._publisher = node.create_publisher(
            msg_type, self._metadata_topic, qos_profile or make_metadata_qos())
        self.published_count = 0
        self.rejected_count = 0

    @property
    def metadata_topic(self):
        return self._metadata_topic

    @property
    def publisher(self):
        return self._publisher

    @property
    def is_open(self):
        return self._ring.is_open

    @property
    def shm_name(self):
        return self._ring.name

    @property
    def slot_count(self):
        return self._ring.options.slot_count

    @property
    def slot_size(self):
        return self._ring.slot_size

    @property
    def total_size(self):
        return self._ring.total_size

    def publish(self, data, metadata=None):
        """Write bytes, attach their descriptor, and publish metadata after the write."""
        with self._lock:
            if self._publisher is None:
                raise RuntimeError('publisher is closed')
            metadata = metadata if metadata is not None else self._msg_type()
            if not isinstance(metadata, self._msg_type):
                raise TypeError('metadata has the wrong message type')
            payload_descriptor(metadata)
            try:
                descriptor = self._ring.write(data)
                if isinstance(metadata, ShmPayload):
                    metadata = descriptor
                else:
                    metadata.payload = descriptor
                self._publisher.publish(metadata)
                self.published_count += 1
                return descriptor
            except Exception:
                self.rejected_count += 1
                raise

    def close(self):
        """Destroy the metadata publisher and release its allocation."""
        with self._lock:
            if self._publisher is not None:
                self._node.destroy_publisher(self._publisher)
                self._publisher = None
            self._ring.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
