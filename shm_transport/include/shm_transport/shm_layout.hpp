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
#include <stdexcept>

namespace shm_transport
{

// Shared-memory wire protocol.
inline constexpr std::uint64_t kShmMagic = 0x004d485332534f52ULL;  // "ROS2SHM\0"
inline constexpr std::uint32_t kShmLayoutVersion = 1U;

/// Little-endian wire header. Keep in sync with shm_transport_py.layout.
struct SharedMemoryHeader
{
  std::uint64_t magic;
  std::uint32_t version;
  std::uint32_t header_size;
  std::uint32_t slot_count;
  std::uint32_t slot_header_size;
  std::uint64_t slot_size;
  std::uint64_t payload_base_offset;
  std::uint64_t total_size;
  std::uint64_t reserved0;
  std::uint64_t reserved1;
};

/// Sequence is odd during writes and nonzero/even for completed snapshots.
struct SlotHeader
{
  std::uint64_t sequence;
  std::uint64_t payload_size;
  std::uint64_t reserved0;
  std::uint64_t reserved1;
};

static_assert(sizeof(SharedMemoryHeader) == 64U);
static_assert(sizeof(SlotHeader) == 32U);

/// A stale, malformed, or unavailable snapshot was rejected.
class ShmFrameInvalid : public std::runtime_error
{
public:
  using std::runtime_error::runtime_error;
};

}  // namespace shm_transport
