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
#include "shm_transport/shm_layout.hpp"

namespace shm_transport::detail
{

void validate_prefix(const std::string & prefix);
SharedMemoryHeader make_layout(std::uint32_t slots, std::uint64_t capacity);
void validate_layout(const SharedMemoryHeader & layout, std::uint64_t mapped_size);

class FileLock
{
public:
  FileLock(int fd, int operation);
  ~FileLock();
  FileLock(const FileLock &) = delete;
  FileLock & operator=(const FileLock &) = delete;

private:
  int fd_;
};

struct MappedRegion
{
  int fd{-1};
  void * address{nullptr};
  std::string name;
  SharedMemoryHeader layout{};
  bool owner{false};

  ~MappedRegion();
  static std::unique_ptr<MappedRegion> create(
    const std::string & prefix, std::uint32_t slots, std::uint64_t capacity);
  static std::unique_ptr<MappedRegion> open(const std::string & name);
};

}  // namespace shm_transport::detail
