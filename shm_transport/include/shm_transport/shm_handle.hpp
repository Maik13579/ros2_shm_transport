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

#include <cstdint>
#include <memory>
#include <string>
#include <vector>
#include <shm_transport_interfaces/msg/shm_payload.hpp>
#include "shm_transport/shm_layout.hpp"

namespace shm_transport
{

/// Thread-safe reader with one cached read-only mapping and owned payload copies.
class ShmHandle
{
public:
  ShmHandle();
  ~ShmHandle();
  ShmHandle(const ShmHandle &) = delete;
  ShmHandle & operator=(const ShmHandle &) = delete;

  std::vector<std::uint8_t> copy_payload(
    const shm_transport_interfaces::msg::ShmPayload & descriptor);
  void close();
  bool is_open() const;
  std::string name() const;

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};

}  // namespace shm_transport
