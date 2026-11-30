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

#include <functional>
#include <mutex>
#include <utility>
#include <rclcpp/rclcpp.hpp>
#include "shm_transport/metadata.hpp"
#include "shm_transport/shm_ring_buffer.hpp"

namespace shm_transport
{

struct ShmPublisherOptions
{
  RingBufferOptions ring;
  rclcpp::QoS qos{make_metadata_qos()};
};

/// Publish raw payload bytes with a ShmPayload or application-defined metadata message.
template<typename MetadataT = shm_transport_interfaces::msg::ShmPayload>
class ShmPublisher
{
public:
  template<typename NodeT>
  ShmPublisher(NodeT & node, const std::string & topic, ShmPublisherOptions options = {})
  : ring_(std::move(options.ring)), metadata_topic_(resolve_metadata_topic(topic))
  {
    // Preserve the node's publisher type, including lifecycle activation semantics.
    auto publisher = node.template create_publisher<MetadataT>(metadata_topic_, options.qos);
    publisher_ = publisher;
    publish_metadata_ = [publisher](const MetadataT & metadata) {publisher->publish(metadata);};
  }

  ~ShmPublisher() {close();}
  ShmPublisher(const ShmPublisher &) = delete;
  ShmPublisher & operator=(const ShmPublisher &) = delete;

  shm_transport_interfaces::msg::ShmPayload publish(
    const std::vector<std::uint8_t> & bytes, MetadataT metadata = MetadataT())
  {
    return publish(bytes.data(), bytes.size(), std::move(metadata));
  }

  shm_transport_interfaces::msg::ShmPayload publish(
    const std::uint8_t * data, std::size_t size, MetadataT metadata = MetadataT())
  {
    std::lock_guard<std::mutex> guard(mutex_);
    if (!publish_metadata_) {throw std::logic_error("publisher is closed");}
    try {
      auto descriptor = ring_.write(data, size);
      payload_descriptor(metadata) = descriptor;
      publish_metadata_(metadata);
      ++published_count_;
      return descriptor;
    } catch (...) {
      ++rejected_count_;
      throw;
    }
  }

  void close()
  {
    std::lock_guard<std::mutex> guard(mutex_);
    publish_metadata_ = {};
    publisher_.reset();
    ring_.close();
  }

  bool is_open() const {return ring_.is_open();}
  std::string shm_name() const {return ring_.name();}
  std::uint32_t slot_count() const {return ring_.slot_count();}
  std::uint64_t slot_size() const {return ring_.slot_size();}
  std::uint64_t total_size() const {return ring_.total_size();}

  std::string metadata_topic() const {return metadata_topic_;}
  rclcpp::PublisherBase::SharedPtr metadata_publisher() const
  {
    std::lock_guard<std::mutex> guard(mutex_);
    return publisher_;
  }
  std::uint64_t published_count() const
  {
    std::lock_guard<std::mutex> guard(mutex_);
    return published_count_;
  }
  std::uint64_t rejected_count() const
  {
    std::lock_guard<std::mutex> guard(mutex_);
    return rejected_count_;
  }

private:
  ShmRingBuffer ring_;
  std::string metadata_topic_;
  rclcpp::PublisherBase::SharedPtr publisher_;
  std::function<void(const MetadataT &)> publish_metadata_;
  mutable std::mutex mutex_;
  std::uint64_t published_count_{0};
  std::uint64_t rejected_count_{0};
};

}  // namespace shm_transport
