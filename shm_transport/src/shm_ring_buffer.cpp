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

#include "shm_transport/shm_ring_buffer.hpp"

#include <sys/file.h>
#include <algorithm>
#include <cstring>
#include <limits>
#include <mutex>
#include <utility>
#include "mapped_region.hpp"

namespace shm_transport
{

struct ShmRingBuffer::Impl
{
  explicit Impl(RingBufferOptions value)
  : options(std::move(value)) {}
  RingBufferOptions options;
  std::unique_ptr<detail::MappedRegion> region;
  std::uint32_t next_slot{0};
  std::uint64_t next_sequence{2};
  mutable std::mutex mutex;
};

ShmRingBuffer::ShmRingBuffer(RingBufferOptions options)
: impl_(std::make_unique<Impl>(std::move(options)))
{
  detail::validate_prefix(impl_->options.name_prefix);
  detail::make_layout(impl_->options.slot_count,
      std::max<std::uint64_t>(1, impl_->options.slot_size_bytes));
}

ShmRingBuffer::~ShmRingBuffer() = default;

shm_transport_interfaces::msg::ShmPayload ShmRingBuffer::write(
  const std::vector<std::uint8_t> & data)
{
  return write(data.data(), data.size());
}

shm_transport_interfaces::msg::ShmPayload ShmRingBuffer::write(
  const std::uint8_t * data, std::size_t size)
{
  if (size != 0U && data == nullptr) {
    throw std::invalid_argument("nonempty payload has a null pointer");
  }
  std::lock_guard<std::mutex> guard(impl_->mutex);
  auto & state = *impl_;
  const auto capacity =
    state.region ? state.region->layout.slot_size : state.options.slot_size_bytes;
  if (size > capacity && capacity != 0U && !state.options.allow_resize) {
    throw std::length_error("payload exceeds slot capacity and resizing is disabled");
  }
  if (!state.region || size > capacity ||
    state.next_sequence > std::numeric_limits<std::uint64_t>::max() - 2U)
  {
    const auto new_capacity = std::max<std::uint64_t>({1, capacity, size});
    auto replacement = detail::MappedRegion::create(
      state.options.name_prefix, state.options.slot_count, new_capacity);
    state.region = std::move(replacement);
    state.next_slot = 0;
    state.next_sequence = 2;
  }
  auto & region = *state.region;
  detail::FileLock lock(region.fd, LOCK_EX);
  auto * bytes = static_cast<std::uint8_t *>(region.address);
  const auto slot_offset = sizeof(SharedMemoryHeader) + state.next_slot * sizeof(SlotHeader);
  const auto payload_offset = region.layout.payload_base_offset + state.next_slot *
    region.layout.slot_size;
  SlotHeader header{state.next_sequence | 1U, size, 0, 0};
  std::memcpy(bytes + slot_offset, &header, sizeof(header));
  if (size != 0U) {std::memcpy(bytes + payload_offset, data, size);}
  header.sequence = state.next_sequence;
  std::memcpy(bytes + slot_offset, &header, sizeof(header));

  shm_transport_interfaces::msg::ShmPayload descriptor;
  descriptor.shm_name = region.name;
  descriptor.slot_index = state.next_slot;
  descriptor.sequence = state.next_sequence;
  descriptor.payload_offset = payload_offset;
  descriptor.payload_size = size;
  state.next_slot = (state.next_slot + 1U) % state.options.slot_count;
  state.next_sequence += 2U;
  return descriptor;
}

void ShmRingBuffer::close()
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  impl_->region.reset();
}

bool ShmRingBuffer::is_open() const
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  return static_cast<bool>(impl_->region);
}

std::string ShmRingBuffer::name() const
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  return impl_->region ? impl_->region->name : "";
}

std::uint32_t ShmRingBuffer::slot_count() const
{
  return impl_->options.slot_count;
}

std::uint64_t ShmRingBuffer::slot_size() const
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  return impl_->region ? impl_->region->layout.slot_size : 0;
}

std::uint64_t ShmRingBuffer::total_size() const
{
  std::lock_guard<std::mutex> guard(impl_->mutex);
  return impl_->region ? impl_->region->layout.total_size : 0;
}

}  // namespace shm_transport
