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
#include <cstdint>
#include <memory>
#include <string>
#include <vector>
#include <shm_transport_interfaces/msg/shm_payload.hpp>

namespace shm_transport
{

struct RingBufferOptions
{
  std::uint32_t slot_count{8};
  std::uint64_t slot_size_bytes{0};  // Zero infers capacity from the first write.
  bool allow_resize{false};
  std::string name_prefix{"ros2_shm"};
};

/// Single-owner, thread-safe writer with a unique name for every allocation.
class ShmRingBuffer
{
public:
  explicit ShmRingBuffer(RingBufferOptions options = {});
  ~ShmRingBuffer();
  ShmRingBuffer(const ShmRingBuffer &) = delete;
  ShmRingBuffer & operator=(const ShmRingBuffer &) = delete;

  /// Copy bytes into the next slot. Throws on invalid input or allocation failure.
  shm_transport_interfaces::msg::ShmPayload write(const std::uint8_t * data, std::size_t size);
  shm_transport_interfaces::msg::ShmPayload write(const std::vector<std::uint8_t> & data);
  /// Unlink and release this allocation. Later writes allocate anew.
  void close();
  bool is_open() const;
  std::string name() const;
  std::uint32_t slot_count() const;
  std::uint64_t slot_size() const;
  std::uint64_t total_size() const;

private:
  struct Impl;
  std::unique_ptr<Impl> impl_;
};

}  // namespace shm_transport
