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

"""ROS 2 metadata subscriptions with validated payload copies."""

import threading

from shm_transport_interfaces.msg import ShmPayload
from shm_transport_py.layout import ShmFrameInvalid
from shm_transport_py.metadata import make_metadata_qos, payload_descriptor, resolve_metadata_topic
from shm_transport_py.shm_handle import ShmHandle


class _State:
    def __init__(self, callback, logger):
        self.callback = callback
        self.logger = logger
        self.handle = ShmHandle()
        self.lock = threading.RLock()
        self.active = True
        self.received_count = 0
        self.rejected_count = 0

    def receive(self, metadata):
        with self.lock:
            if not self.active:
                return
            try:
                data = self.handle.copy_payload(payload_descriptor(metadata))
            except ShmFrameInvalid as error:
                self.rejected_count += 1
                self.logger.debug(f'Rejected shared-memory snapshot: {error}')
                return
            self.received_count += 1
            self.callback(data, metadata)


class ShmSubscriber:
    """Deliver owned bytes and metadata; drop stale snapshots before invoking the callback."""

    def __init__(self, node, topic, callback, msg_type=ShmPayload, *, qos_profile=None,
                 callback_group=None):
        if not callable(callback):
            raise TypeError('callback must be callable')
        self._node = node
        self._metadata_topic = resolve_metadata_topic(topic)
        self._state = _State(callback, node.get_logger())
        self._subscription = node.create_subscription(
            msg_type, self._metadata_topic, self._state.receive,
            qos_profile or make_metadata_qos(), callback_group=callback_group)

    @property
    def metadata_topic(self):
        return self._metadata_topic

    @property
    def subscription(self):
        return self._subscription

    @property
    def received_count(self):
        with self._state.lock:
            return self._state.received_count

    @property
    def rejected_count(self):
        with self._state.lock:
            return self._state.rejected_count

    def close(self):
        """Unsubscribe, finish any running callback, and release the mapping."""
        if self._subscription is not None:
            self._node.destroy_subscription(self._subscription)
            self._subscription = None
        with self._state.lock:
            self._state.active = False
            self._state.handle.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
