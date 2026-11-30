// Copyright 2026 Maik Knof
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

#pragma once

#include <cstddef>
#include <string>
#include <rclcpp/qos.hpp>
#include <shm_transport_interfaces/msg/shm_payload.hpp>

namespace shm_transport
{

std::string resolve_metadata_topic(const std::string & topic);
rclcpp::QoS make_metadata_qos(
  bool reliable = false, bool transient_local = false, std::size_t depth = 1);

/// Application metadata messages carry a ShmPayload in their `payload` field.
template<typename MetadataT>
auto & payload_descriptor(MetadataT & metadata)
{
  return metadata.payload;
}

inline auto & payload_descriptor(shm_transport_interfaces::msg::ShmPayload & metadata)
{
  return metadata;
}

inline const auto & payload_descriptor(
  const shm_transport_interfaces::msg::ShmPayload & metadata)
{
  return metadata;
}

}  // namespace shm_transport
