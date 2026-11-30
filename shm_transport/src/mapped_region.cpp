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

#include "mapped_region.hpp"

#include <fcntl.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <unistd.h>

#include <algorithm>
#include <array>
#include <cerrno>
#include <cstring>
#include <iomanip>
#include <limits>
#include <sstream>
#include <system_error>

static_assert(__BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__, "SHM requires little-endian hosts");

namespace shm_transport::detail
{
namespace
{

bool valid_character(char value)
{
  return (value >= 'a' && value <= 'z') || (value >= 'A' && value <= 'Z') ||
         (value >= '0' && value <= '9') || value == '_';
}

std::string unique_name(const std::string & prefix)
{
  std::array<unsigned char, 16> token{};
  std::size_t offset = 0;
  while (offset < token.size()) {
    const auto count = ::getrandom(token.data() + offset, token.size() - offset, 0);
    if (count < 0) {
      if (errno == EINTR) {continue;}
      throw std::system_error(errno, std::generic_category(), "getrandom");
    }
    offset += static_cast<std::size_t>(count);
  }
  std::ostringstream name;
  name << '/' << prefix << '_';
  for (const auto byte : token) {
    name << std::hex << std::setw(2) << std::setfill('0') << static_cast<unsigned int>(byte);
  }
  return name.str();
}

void map_region(MappedRegion & region, std::uint64_t size, int protection)
{
  region.address = ::mmap(nullptr, size, protection, MAP_SHARED, region.fd, 0);
  if (region.address == MAP_FAILED) {
    region.address = nullptr;
    throw std::system_error(errno, std::generic_category(), "mmap " + region.name);
  }
}

}  // namespace

void validate_prefix(const std::string & prefix)
{
  if (prefix.empty() || prefix.size() > 80U) {
    throw std::invalid_argument(
        "name_prefix must contain 1 to 80 ASCII letters, digits or underscores");
  }
  for (const auto value : prefix) {
    if (!valid_character(value)) {
      throw std::invalid_argument(
          "name_prefix must contain only ASCII letters, digits or underscores");
    }
  }
}

SharedMemoryHeader make_layout(std::uint32_t slots, std::uint64_t capacity)
{
  if (slots == 0U || capacity == 0U) {
    throw std::invalid_argument("slot_count and slot capacity must be positive");
  }
  const auto base = sizeof(SharedMemoryHeader) + std::uint64_t{slots} *sizeof(SlotHeader);
  const auto limit = std::min<std::uint64_t>(
    std::numeric_limits<std::size_t>::max(), std::numeric_limits<off_t>::max());
  if (base > limit || capacity > (limit - base) / slots) {
    throw std::length_error("shared-memory allocation exceeds the platform size limit");
  }
  return {kShmMagic, kShmLayoutVersion, sizeof(SharedMemoryHeader), slots, sizeof(SlotHeader),
    capacity, base, base + slots * capacity, 0, 0};
}

void validate_layout(const SharedMemoryHeader & layout, std::uint64_t mapped_size)
{
  if (layout.magic != kShmMagic || layout.version != kShmLayoutVersion ||
    layout.header_size != sizeof(SharedMemoryHeader) ||
    layout.slot_header_size != sizeof(SlotHeader))
  {
    throw ShmFrameInvalid("unsupported shared-memory layout");
  }
  try {
    const auto expected = make_layout(layout.slot_count, layout.slot_size);
    if (layout.payload_base_offset != expected.payload_base_offset ||
      layout.total_size != expected.total_size || mapped_size != expected.total_size)
    {
      throw ShmFrameInvalid("shared-memory dimensions do not match the object size");
    }
  } catch (const std::invalid_argument & error) {
    throw ShmFrameInvalid(error.what());
  } catch (const std::length_error & error) {
    throw ShmFrameInvalid(error.what());
  }
}

FileLock::FileLock(int fd, int operation)
: fd_(fd)
{
  while (::flock(fd_, operation) != 0) {
    if (errno != EINTR) {
      throw std::system_error(errno, std::generic_category(), "flock");
    }
  }
}

FileLock::~FileLock()
{
  while (::flock(fd_, LOCK_UN) != 0 && errno == EINTR) {}
}

MappedRegion::~MappedRegion()
{
  if (owner && !name.empty()) {::shm_unlink(name.c_str());}
  if (address != nullptr) {::munmap(address, layout.total_size);}
  if (fd >= 0) {::close(fd);}
}

std::unique_ptr<MappedRegion> MappedRegion::create(
  const std::string & prefix, std::uint32_t slots, std::uint64_t capacity)
{
  validate_prefix(prefix);
  auto region = std::make_unique<MappedRegion>();
  region->layout = make_layout(slots, capacity);
  for (int attempt = 0; attempt < 16; ++attempt) {
    region->name = unique_name(prefix);
    region->fd = ::shm_open(region->name.c_str(), O_CREAT | O_EXCL | O_RDWR | O_CLOEXEC, 0600);
    if (region->fd >= 0) {break;}
    if (errno != EEXIST) {
      throw std::system_error(errno, std::generic_category(), "shm_open " + region->name);
    }
  }
  if (region->fd < 0) {throw std::runtime_error("could not allocate a unique shared-memory name");}
  region->owner = true;
  FileLock lock(region->fd, LOCK_EX);
  if (::ftruncate(region->fd, static_cast<off_t>(region->layout.total_size)) != 0) {
    throw std::system_error(errno, std::generic_category(), "ftruncate " + region->name);
  }
  map_region(*region, region->layout.total_size, PROT_READ | PROT_WRITE);
  // New POSIX shared-memory objects are zero-filled, including all slot headers.
  std::memcpy(region->address, &region->layout, sizeof(SharedMemoryHeader));
  return region;
}

std::unique_ptr<MappedRegion> MappedRegion::open(const std::string & name)
{
  if (name.size() < 2U || name.size() > 250U || name.front() != '/') {
    throw ShmFrameInvalid("invalid shared-memory object name");
  }
  for (std::size_t index = 1; index < name.size(); ++index) {
    if (!valid_character(name[index])) {throw ShmFrameInvalid("invalid shared-memory object name");}
  }
  auto region = std::make_unique<MappedRegion>();
  region->name = name;
  region->fd = ::shm_open(name.c_str(), O_RDONLY | O_CLOEXEC, 0);
  if (region->fd < 0) {
    throw ShmFrameInvalid("cannot open shared-memory object " + name + ": " + std::strerror(errno));
  }
  FileLock lock(region->fd, LOCK_SH);
  struct stat info {};
  if (::fstat(region->fd, &info) != 0) {
    throw std::system_error(errno, std::generic_category(), "fstat " + name);
  }
  if (info.st_size < static_cast<off_t>(sizeof(SharedMemoryHeader))) {
    throw ShmFrameInvalid("shared-memory object is smaller than its header");
  }
  region->layout.total_size = static_cast<std::uint64_t>(info.st_size);
  map_region(*region, region->layout.total_size, PROT_READ);
  SharedMemoryHeader header{};
  std::memcpy(&header, region->address, sizeof(header));
  validate_layout(header, region->layout.total_size);
  region->layout = header;
  return region;
}

}  // namespace shm_transport::detail
