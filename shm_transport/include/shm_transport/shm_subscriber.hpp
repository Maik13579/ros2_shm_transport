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
#include <memory>
#include <mutex>
#include <utility>
#include <rclcpp/rclcpp.hpp>
#include "shm_transport/metadata.hpp"
#include "shm_transport/shm_handle.hpp"

namespace shm_transport
{

struct ShmSubscriberOptions
{
  rclcpp::QoS qos{make_metadata_qos()};
  rclcpp::SubscriptionOptions subscription_options;
};

/// Copy validated snapshots into callback-owned storage; stale descriptors are dropped.
template<typename MetadataT = shm_transport_interfaces::msg::ShmPayload>
class ShmSubscriber
{
public:
  using Callback = std::function<void(std::vector<std::uint8_t>,
      typename MetadataT::ConstSharedPtr)>;

  template<typename NodeT>
  ShmSubscriber(
    NodeT & node, const std::string & topic, Callback callback, ShmSubscriberOptions options = {})
  : metadata_topic_(resolve_metadata_topic(topic)),
    state_(std::make_shared<State>(std::move(callback), node.get_logger()))
  {
    if (!state_->callback) {throw std::invalid_argument("callback must not be empty");}
    subscription_ = node.template create_subscription<MetadataT>(
      metadata_topic_, options.qos,
      [state = state_](typename MetadataT::ConstSharedPtr metadata) {
        std::lock_guard<std::recursive_mutex> guard(state->mutex);
        if (!state->active) {return;}
        std::vector<std::uint8_t> bytes;
        try {
          bytes = state->handle.copy_payload(payload_descriptor(*metadata));
        } catch (const ShmFrameInvalid & error) {
          ++state->rejected_count;
          RCLCPP_DEBUG(state->logger, "Rejected shared-memory snapshot: %s", error.what());
          return;
        }
        ++state->received_count;
        // Application exceptions retain the executor's normal error-handling behavior.
        state->callback(std::move(bytes), std::move(metadata));
      }, options.subscription_options);
  }

  ~ShmSubscriber() {close();}
  ShmSubscriber(const ShmSubscriber &) = delete;
  ShmSubscriber & operator=(const ShmSubscriber &) = delete;

  void close()
  {
    subscription_.reset();
    std::lock_guard<std::recursive_mutex> guard(state_->mutex);
    state_->active = false;
    state_->handle.close();
  }
  std::string metadata_topic() const {return metadata_topic_;}
  typename rclcpp::Subscription<MetadataT>::SharedPtr subscription() const {return subscription_;}
  std::uint64_t received_count() const
  {
    std::lock_guard<std::recursive_mutex> guard(state_->mutex);
    return state_->received_count;
  }
  std::uint64_t rejected_count() const
  {
    std::lock_guard<std::recursive_mutex> guard(state_->mutex);
    return state_->rejected_count;
  }

private:
  struct State
  {
    State(Callback value, rclcpp::Logger log)
    : callback(std::move(value)), logger(log) {}
    Callback callback;
    rclcpp::Logger logger;
    ShmHandle handle;
    std::recursive_mutex mutex;
    bool active{true};
    std::uint64_t received_count{0};
    std::uint64_t rejected_count{0};
  };
  std::string metadata_topic_;
  std::shared_ptr<State> state_;
  typename rclcpp::Subscription<MetadataT>::SharedPtr subscription_;
};

}  // namespace shm_transport
