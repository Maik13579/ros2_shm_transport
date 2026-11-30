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

# Optional owner-published diagnostics. The core creates no implicit status topic.
std_msgs/Header header
string metadata_topic
ShmPayload payload
uint32 slot_count
uint64 slot_size_bytes
uint64 total_size_bytes
uint64 published_messages
uint64 rejected_messages
bool initialized
string message
