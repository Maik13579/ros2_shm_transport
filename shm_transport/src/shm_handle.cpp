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

#include "shm_transport/shm_handle.hpp"

#include <mutex>
#include "mapped_region.hpp"

namespace shm_transport
{

struct ShmHandle::Impl
{
  std::unique_ptr<detail::MappedRegion> region;
  mutable std::mutex mutex;
};

ShmHandle::ShmHandle()
: impl_(std::make_unique<Impl>()) {}
ShmHandle::~ShmHandle() = default;

std::vector<std::uint8_t> ShmHandle::copy_payload(
  const shm_transport_interfaces::msg::ShmPayload & descriptor)
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  if (!impl_->region || impl_->region->name != descriptor.shm_name) {
    auto replacement = detail::MappedRegion::open(descriptor.shm_name);
    impl_->region = std::move(replacement);
  }
  const auto & region = *impl_->region;
  const auto & layout = region.layout;
  if (descriptor.slot_index >= layout.slot_count || descriptor.sequence == 0U ||
    descriptor.sequence % 2U != 0U || descriptor.payload_size > layout.slot_size)
  {
    throw ShmFrameInvalid("invalid slot, sequence, or payload size");
  }
  const auto expected_offset = layout.payload_base_offset + descriptor.slot_index *
    layout.slot_size;
  if (descriptor.payload_offset != expected_offset) {
    throw ShmFrameInvalid("payload offset does not identify the advertised slot");
  }

  const auto * bytes = static_cast<const std::uint8_t *>(region.address);
  const auto & slot = *reinterpret_cast<const SlotHeader *>(
    bytes + sizeof(SharedMemoryHeader) + descriptor.slot_index * sizeof(SlotHeader));
  const auto before_sequence = __atomic_load_n(&slot.sequence, __ATOMIC_ACQUIRE);
  const auto before_size = __atomic_load_n(&slot.payload_size, __ATOMIC_ACQUIRE);
  if (before_sequence != descriptor.sequence || (before_sequence % 2U) != 0U) {
    throw ShmFrameInvalid("slot is being written or metadata is stale");
  }
  std::vector<std::uint8_t> payload(
    bytes + expected_offset, bytes + expected_offset + descriptor.payload_size);
  const auto after_sequence = __atomic_load_n(&slot.sequence, __ATOMIC_ACQUIRE);
  const auto after_size = __atomic_load_n(&slot.payload_size, __ATOMIC_ACQUIRE);
  if (before_sequence != after_sequence || (after_sequence % 2U) != 0U ||
    before_size != after_size || after_size != descriptor.payload_size)
  {
    throw ShmFrameInvalid("slot changed while payload was copied");
  }
  return payload;
}

void ShmHandle::close()
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  impl_->region.reset();
}

bool ShmHandle::is_open() const
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  return static_cast<bool>(impl_->region);
}

std::string ShmHandle::name() const
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  return impl_->region ? impl_->region->name : "";
}

}  // namespace shm_transport
