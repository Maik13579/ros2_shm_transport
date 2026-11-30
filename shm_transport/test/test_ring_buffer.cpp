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

#include <gtest/gtest.h>

#include <fcntl.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <unistd.h>

#include <atomic>
#include <cstring>
#include <functional>
#include <limits>
#include <mutex>
#include <numeric>
#include <thread>
#include <vector>

#include "shm_transport/shm_handle.hpp"
#include "shm_transport/shm_ring_buffer.hpp"

using shm_transport::RingBufferOptions;
using shm_transport::ShmFrameInvalid;
using shm_transport::ShmHandle;
using shm_transport::ShmRingBuffer;
using shm_transport::SharedMemoryHeader;
using shm_transport::SlotHeader;
using shm_transport_interfaces::msg::ShmPayload;

namespace
{
void edit_header(
  const ShmPayload & descriptor,
  const std::function<void(SharedMemoryHeader &)> & edit)
{
  const int fd = ::shm_open(descriptor.shm_name.c_str(), O_RDWR, 0);
  ASSERT_GE(fd, 0);
  SharedMemoryHeader header{};
  ASSERT_EQ(::pread(fd, &header, sizeof(header), 0), static_cast<ssize_t>(sizeof(header)));
  edit(header);
  EXPECT_EQ(::pwrite(fd, &header, sizeof(header), 0), static_cast<ssize_t>(sizeof(header)));
  ::close(fd);
}
}  // namespace

TEST(RingBuffer, RoundTripAllByteValuesAndWraparound)
{
  RingBufferOptions options;
  options.slot_count = 2;
  options.slot_size_bytes = 256;
  ShmRingBuffer ring(options);
  ShmHandle reader;
  std::vector<std::uint8_t> bytes(256);
  std::iota(bytes.begin(), bytes.end(), 0);
  const auto first = ring.write(bytes);
  EXPECT_EQ(reader.copy_payload(first), bytes);
  const auto second = ring.write(std::vector<std::uint8_t>{7, 8});
  EXPECT_EQ(second.slot_index, 1U);
  EXPECT_EQ(reader.copy_payload(first), bytes);
  const auto third = ring.write(std::vector<std::uint8_t>{9});
  EXPECT_EQ(third.slot_index, 0U);
  EXPECT_EQ(third.sequence, 6U);
  EXPECT_THROW(reader.copy_payload(first), ShmFrameInvalid);
  EXPECT_EQ(reader.copy_payload(second), (std::vector<std::uint8_t>{7, 8}));
  EXPECT_EQ(reader.copy_payload(third), (std::vector<std::uint8_t>{9}));
}

TEST(RingBuffer, EmptyPayloadAndOwnedCopyLifetime)
{
  ShmRingBuffer ring;
  ShmHandle reader;
  const auto empty = ring.write(nullptr, 0);
  EXPECT_TRUE(reader.copy_payload(empty).empty());
  const auto descriptor = ring.write(std::vector<std::uint8_t>{42});
  const auto bytes = reader.copy_payload(descriptor);
  ring.close();
  reader.close();
  EXPECT_EQ(bytes, (std::vector<std::uint8_t>{42}));
  EXPECT_FALSE(ring.is_open());
  EXPECT_FALSE(reader.is_open());
}

TEST(RingBuffer, RejectsInvalidConfigurationBeforeAllocation)
{
  RingBufferOptions options;
  options.slot_count = 0;
  EXPECT_THROW(ShmRingBuffer invalid(options), std::invalid_argument);
  options.slot_count = 2;
  options.slot_size_bytes = std::numeric_limits<std::uint64_t>::max();
  EXPECT_THROW(ShmRingBuffer invalid(options), std::length_error);
  options.slot_size_bytes = 16;
  options.name_prefix = "../invalid";
  EXPECT_THROW(ShmRingBuffer invalid(options), std::invalid_argument);
  ShmRingBuffer ring;
  EXPECT_THROW(ring.write(nullptr, 4), std::invalid_argument);
  EXPECT_FALSE(ring.is_open());
}

TEST(RingBuffer, OversizedWritePreservesThePreviousSnapshot)
{
  RingBufferOptions options;
  options.slot_size_bytes = 2;
  ShmRingBuffer ring(options);
  ShmHandle reader;
  const auto descriptor = ring.write(std::vector<std::uint8_t>{1, 2});
  EXPECT_THROW(ring.write(std::vector<std::uint8_t>{1, 2, 3}), std::length_error);
  EXPECT_EQ(reader.copy_payload(descriptor), (std::vector<std::uint8_t>{1, 2}));
}

TEST(RingBuffer, ResizeAndRestartUseNewAllocationIdentities)
{
  RingBufferOptions options;
  options.slot_count = 1;
  options.allow_resize = true;
  options.name_prefix = "shm_transport_resize_test";
  ShmRingBuffer ring(options);
  ShmHandle reader;
  const auto first = ring.write(std::vector<std::uint8_t>{1});
  const auto owned = reader.copy_payload(first);
  const auto resized = ring.write(std::vector<std::uint8_t>{2, 3, 4});
  EXPECT_NE(first.shm_name, resized.shm_name);
  EXPECT_EQ(reader.copy_payload(resized), (std::vector<std::uint8_t>{2, 3, 4}));
  EXPECT_THROW(reader.copy_payload(first), ShmFrameInvalid);
  ring.close();
  const auto restarted = ring.write(std::vector<std::uint8_t>{5});
  EXPECT_NE(restarted.shm_name, resized.shm_name);
  EXPECT_EQ(reader.copy_payload(restarted), (std::vector<std::uint8_t>{5}));
  EXPECT_EQ(owned, (std::vector<std::uint8_t>{1}));
}

TEST(RingBuffer, ConcurrentPublishersWithTheSamePrefixOwnDifferentObjects)
{
  ShmRingBuffer first;
  ShmRingBuffer second;
  ShmHandle reader;
  const auto a = first.write(std::vector<std::uint8_t>{1});
  const auto b = second.write(std::vector<std::uint8_t>{2});
  EXPECT_NE(a.shm_name, b.shm_name);
  first.close();
  EXPECT_EQ(reader.copy_payload(b), (std::vector<std::uint8_t>{2}));
}

TEST(RingBuffer, DestructionUnlinksOnlyTheOwnedObject)
{
  ShmPayload descriptor;
  {
    ShmRingBuffer ring;
    descriptor = ring.write(std::vector<std::uint8_t>{1});
    const auto path = "/dev/shm/" + descriptor.shm_name.substr(1);
    EXPECT_EQ(::access(path.c_str(), F_OK), 0);
  }
  ShmHandle reader;
  EXPECT_THROW(reader.copy_payload(descriptor), ShmFrameInvalid);
}

TEST(Handle, RejectsForgedDescriptors)
{
  RingBufferOptions options;
  options.slot_count = 2;
  options.slot_size_bytes = 8;
  ShmRingBuffer ring(options);
  ShmHandle reader;
  const auto valid = ring.write(std::vector<std::uint8_t>{1, 2, 3});
  const std::vector<std::function<void(ShmPayload &)>> changes{
    [](auto & d) {d.slot_index = 2;},
    [](auto & d) {d.sequence = 0;},
    [](auto & d) {d.sequence |= 1;},
    [](auto & d) {d.sequence += 2;},
    [](auto & d) {d.payload_size = 9;},
    [](auto & d) {d.payload_size = 2;},
    [](auto & d) {d.payload_offset += 1;},
    [](auto & d) {d.payload_offset += 8;},
    [](auto & d) {d.payload_offset = std::numeric_limits<std::uint64_t>::max();},
    [](auto & d) {d.shm_name = "/../../etc/passwd";}
  };
  for (const auto & change : changes) {
    auto invalid = valid;
    change(invalid);
    EXPECT_THROW(reader.copy_payload(invalid), ShmFrameInvalid);
  }
  EXPECT_EQ(reader.copy_payload(valid), (std::vector<std::uint8_t>{1, 2, 3}));
}

TEST(Handle, RejectsMalformedAllocationHeaders)
{
  const std::vector<std::function<void(SharedMemoryHeader &)>> changes{
    [](auto & h) {h.magic = 0;},
    [](auto & h) {h.version += 1;},
    [](auto & h) {h.header_size = 0;},
    [](auto & h) {h.slot_header_size = 0;},
    [](auto & h) {h.slot_count = 0;},
    [](auto & h) {h.slot_size = 0;},
    [](auto & h) {h.slot_size = std::numeric_limits<std::uint64_t>::max();},
    [](auto & h) {h.payload_base_offset += 1;},
    [](auto & h) {h.total_size -= 1;}
  };
  for (const auto & change : changes) {
    ShmRingBuffer ring;
    const auto descriptor = ring.write(std::vector<std::uint8_t>{1});
    edit_header(descriptor, change);
    ShmHandle reader;
    EXPECT_THROW(reader.copy_payload(descriptor), ShmFrameInvalid);
    EXPECT_FALSE(reader.is_open());
  }
}

TEST(Handle, RejectsAnInterruptedWrite)
{
  ShmRingBuffer ring;
  const auto descriptor = ring.write(std::vector<std::uint8_t>{1});
  const int fd = ::shm_open(descriptor.shm_name.c_str(), O_RDWR, 0);
  ASSERT_GE(fd, 0);
  const std::uint64_t odd_sequence = descriptor.sequence | 1;
  EXPECT_EQ(::pwrite(fd, &odd_sequence, sizeof(odd_sequence), sizeof(SharedMemoryHeader)),
    static_cast<ssize_t>(sizeof(odd_sequence)));
  ::close(fd);
  ShmHandle reader;
  EXPECT_THROW(reader.copy_payload(descriptor), ShmFrameInvalid);
}

TEST(RingBuffer, ConcurrentCopiesAreCompleteSnapshots)
{
  RingBufferOptions options;
  options.slot_count = 1;
  options.slot_size_bytes = 4096;
  ShmRingBuffer ring(options);
  ShmHandle reader;
  std::mutex descriptor_mutex;
  ShmPayload latest;
  std::atomic<bool> done{false};
  std::thread writer([&]() {
      for (int index = 0; index < 1000; ++index) {
        auto descriptor = ring.write(std::vector<std::uint8_t>(4096, index % 256));
        std::lock_guard<std::mutex> guard(descriptor_mutex);
        latest = descriptor;
      }
      done = true;
    });
  std::size_t invalid_bytes = 0;
  do {
    ShmPayload descriptor;
    {
      std::lock_guard<std::mutex> guard(descriptor_mutex);
      descriptor = latest;
    }
    if (descriptor.sequence == 0) {std::this_thread::yield(); continue;}
    try {
      const auto bytes = reader.copy_payload(descriptor);
      const auto expected = static_cast<std::uint8_t>((descriptor.sequence / 2 - 1) % 256);
      for (const auto byte : bytes) {
        invalid_bytes += byte != expected;
      }
    } catch (const ShmFrameInvalid &) {
    }
  } while (!done);
  writer.join();
  const auto final = reader.copy_payload(latest);
  EXPECT_EQ(invalid_bytes, 0U);
  EXPECT_EQ(final, std::vector<std::uint8_t>(4096, 999 % 256));
}
