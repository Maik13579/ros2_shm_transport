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

#include <chrono>
#include <functional>
#include <memory>
#include <vector>
#include <rclcpp/rclcpp.hpp>
#include <rclcpp_lifecycle/lifecycle_node.hpp>
#include <shm_transport_interfaces/msg/shm_transport_status.hpp>
#include "shm_transport/shm_publisher.hpp"
#include "shm_transport/shm_subscriber.hpp"

using shm_transport_interfaces::msg::ShmPayload;
using shm_transport_interfaces::msg::ShmTransportStatus;

class RosTransport : public ::testing::Test
{
protected:
  static void SetUpTestSuite() {rclcpp::init(0, nullptr);}
  static void TearDownTestSuite() {rclcpp::shutdown();}
  void SetUp() override
  {
    publisher_node = std::make_shared<rclcpp::Node>("shm_test_publisher");
    subscriber_node = std::make_shared<rclcpp::Node>("shm_test_subscriber");
    executor.add_node(publisher_node);
    executor.add_node(subscriber_node);
  }
  bool until(const std::function<bool()> & predicate)
  {
    const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(5);
    while (!predicate() && std::chrono::steady_clock::now() < deadline) {
      executor.spin_some(std::chrono::milliseconds(10));
    }
    return predicate();
  }
  shm_transport::ShmPublisherOptions publisher_options()
  {
    shm_transport::ShmPublisherOptions options;
    options.qos = shm_transport::make_metadata_qos(true, true);
    return options;
  }
  shm_transport::ShmSubscriberOptions subscriber_options()
  {
    shm_transport::ShmSubscriberOptions options;
    options.qos = shm_transport::make_metadata_qos(true, true);
    return options;
  }
  rclcpp::Node::SharedPtr publisher_node;
  rclcpp::Node::SharedPtr subscriber_node;
  rclcpp::executors::SingleThreadedExecutor executor;
};

TEST_F(RosTransport, LateSubscriberReceivesTheRetainedSnapshot)
{
  shm_transport::ShmPublisher<> publisher(*publisher_node, "/shm_test/late", publisher_options());
  const auto descriptor = publisher.publish(std::vector<std::uint8_t>{0, 127, 128, 255});
  EXPECT_TRUE(publisher.is_open());
  EXPECT_EQ(publisher.shm_name(), descriptor.shm_name);
  EXPECT_EQ(publisher.slot_count(), 8U);
  EXPECT_EQ(publisher.slot_size(), 4U);
  EXPECT_GT(publisher.total_size(), 8U * 4U);
  std::vector<std::uint8_t> received;
  shm_transport::ShmSubscriber<> subscriber(*subscriber_node, "/shm_test/late",
    [&](auto bytes, auto metadata) {
      received = std::move(bytes);
      EXPECT_EQ(metadata->shm_name, descriptor.shm_name);
    }, subscriber_options());
  ASSERT_TRUE(until([&]() {return subscriber.received_count() == 1;}));
  EXPECT_EQ(received, (std::vector<std::uint8_t>{0, 127, 128, 255}));
  EXPECT_EQ(publisher.published_count(), 1U);
  EXPECT_EQ(subscriber.rejected_count(), 0U);
}

TEST_F(RosTransport, ApplicationMetadataRetainsItsFields)
{
  shm_transport::ShmPublisher<ShmTransportStatus> publisher(
    *publisher_node, "/shm_test/nested", publisher_options());
  ShmTransportStatus metadata;
  metadata.header.frame_id = "test_frame";
  metadata.message = "application metadata";
  publisher.publish(std::vector<std::uint8_t>{42}, metadata);
  bool received = false;
  shm_transport::ShmSubscriber<ShmTransportStatus> subscriber(*subscriber_node, "/shm_test/nested",
    [&](auto bytes, auto message) {
      EXPECT_EQ(bytes, (std::vector<std::uint8_t>{42}));
      EXPECT_EQ(message->header.frame_id, "test_frame");
      EXPECT_EQ(message->message, "application metadata");
      received = true;
    }, subscriber_options());
  EXPECT_TRUE(until([&]() {return received;}));
}

TEST_F(RosTransport, StaleDescriptorIsDroppedAndTheNextSnapshotIsDelivered)
{
  shm_transport::RingBufferOptions options;
  options.slot_count = 1;
  shm_transport::ShmRingBuffer ring(options);
  const auto stale = ring.write(std::vector<std::uint8_t>{1});
  const auto latest = ring.write(std::vector<std::uint8_t>{2});
  auto publisher = publisher_node->create_publisher<ShmPayload>(
    "/shm_test/stale/_shm", shm_transport::make_metadata_qos(true, true));
  int callbacks = 0;
  shm_transport::ShmSubscriber<> subscriber(*subscriber_node, "/shm_test/stale",
    [&](auto bytes, auto) {
      EXPECT_EQ(bytes, (std::vector<std::uint8_t>{2}));
      ++callbacks;
    }, subscriber_options());
  publisher->publish(stale);
  ASSERT_TRUE(until([&]() {return subscriber.rejected_count() == 1;}));
  EXPECT_EQ(callbacks, 0);
  publisher->publish(latest);
  ASSERT_TRUE(until([&]() {return callbacks == 1;}));
}

TEST_F(RosTransport, LifecycleSubscriberAndExplicitCallbackGroup)
{
  auto lifecycle_node =
    std::make_shared<rclcpp_lifecycle::LifecycleNode>("shm_lifecycle_subscriber");
  executor.add_node(lifecycle_node->get_node_base_interface());
  auto options = subscriber_options();
  options.subscription_options.callback_group = lifecycle_node->create_callback_group(
    rclcpp::CallbackGroupType::MutuallyExclusive);
  bool received = false;
  shm_transport::ShmSubscriber<> subscriber(*lifecycle_node, "/shm_test/lifecycle",
    [&](auto bytes, auto) {received = bytes == std::vector<std::uint8_t>{7};}, options);
  shm_transport::ShmPublisher<> publisher(*publisher_node, "/shm_test/lifecycle",
    publisher_options());
  publisher.publish(std::vector<std::uint8_t>{7});
  EXPECT_TRUE(until([&]() {return received;}));
}

TEST_F(RosTransport, LifecyclePublisherHonorsActivation)
{
  auto lifecycle_node =
    std::make_shared<rclcpp_lifecycle::LifecycleNode>("shm_lifecycle_publisher");
  executor.add_node(lifecycle_node->get_node_base_interface());
  shm_transport::ShmPublisher<> publisher(*lifecycle_node, "/shm_test/managed",
    publisher_options());
  std::vector<std::uint8_t> received;
  shm_transport::ShmSubscriber<> subscriber(*subscriber_node, "/shm_test/managed",
    [&](auto bytes, auto) {received = std::move(bytes);}, subscriber_options());
  ASSERT_TRUE(until([&]() {return publisher.metadata_publisher()->get_subscription_count() == 1;}));
  publisher.publish(std::vector<std::uint8_t>{1});
  const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(100);
  while (std::chrono::steady_clock::now() < deadline) {executor.spin_some();}
  EXPECT_TRUE(received.empty());
  lifecycle_node->configure();
  lifecycle_node->activate();
  publisher.publish(std::vector<std::uint8_t>{2});
  ASSERT_TRUE(until([&]() {return !received.empty();}));
  EXPECT_EQ(received, (std::vector<std::uint8_t>{2}));
  lifecycle_node->deactivate();
}

TEST_F(RosTransport, CallbackCanCloseTheSubscriber)
{
  std::unique_ptr<shm_transport::ShmSubscriber<>> subscriber;
  bool received = false;
  subscriber = std::make_unique<shm_transport::ShmSubscriber<>>(
    *subscriber_node, "/shm_test/close", [&](auto, auto) {
      subscriber->close();
      received = true;
    }, subscriber_options());
  shm_transport::ShmPublisher<> publisher(*publisher_node, "/shm_test/close", publisher_options());
  publisher.publish(std::vector<std::uint8_t>{9});
  EXPECT_TRUE(until([&]() {return received;}));
  EXPECT_FALSE(subscriber->subscription());
}

TEST_F(RosTransport, ClosedPublisherRejectsFurtherWrites)
{
  shm_transport::ShmPublisher<> publisher(*publisher_node, "/shm_test/closed");
  publisher.close();
  EXPECT_FALSE(publisher.is_open());
  EXPECT_TRUE(publisher.shm_name().empty());
  EXPECT_EQ(publisher.slot_size(), 0U);
  EXPECT_EQ(publisher.total_size(), 0U);
  EXPECT_THROW(publisher.publish(std::vector<std::uint8_t>{1}), std::logic_error);
}

TEST(Metadata, TopicAndQosValidation)
{
  EXPECT_EQ(shm_transport::resolve_metadata_topic("/test/"), "/test/_shm");
  EXPECT_EQ(shm_transport::resolve_metadata_topic("/test/_shm"), "/test/_shm");
  EXPECT_THROW(shm_transport::resolve_metadata_topic("/"), std::invalid_argument);
  EXPECT_THROW(shm_transport::make_metadata_qos(false, false, 0), std::invalid_argument);
  const auto qos = shm_transport::make_metadata_qos(true, true, 3).get_rmw_qos_profile();
  EXPECT_EQ(qos.depth, 3U);
  EXPECT_EQ(qos.reliability, RMW_QOS_POLICY_RELIABILITY_RELIABLE);
  EXPECT_EQ(qos.durability, RMW_QOS_POLICY_DURABILITY_TRANSIENT_LOCAL);
}
