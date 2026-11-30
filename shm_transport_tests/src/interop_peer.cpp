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

#include <chrono>
#include <iomanip>
#include <iostream>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

#include <rclcpp/rclcpp.hpp>
#include "shm_transport/shm_handle.hpp"
#include "shm_transport/shm_publisher.hpp"
#include "shm_transport/shm_subscriber.hpp"

namespace
{
using shm_transport_interfaces::msg::ShmPayload;

std::vector<std::uint8_t> decode(const std::string & hex)
{
  if (hex == "-") {return {};}
  if (hex.size() % 2 != 0) {throw std::invalid_argument("odd hex length");}
  std::vector<std::uint8_t> bytes;
  for (std::size_t index = 0; index < hex.size(); index += 2) {
    bytes.push_back(static_cast<std::uint8_t>(std::stoul(hex.substr(index, 2), nullptr, 16)));
  }
  return bytes;
}

void print_bytes(const std::vector<std::uint8_t> & bytes)
{
  std::ostringstream output;
  output << "DATA ";
  if (bytes.empty()) {output << '-';}
  for (auto byte : bytes) {
    output << std::hex << std::setw(2) << std::setfill('0') << static_cast<unsigned int>(byte);
  }
  std::cout << output.str() << std::endl;
}

void print_descriptor(const ShmPayload & descriptor)
{
  std::cout << "OK " << descriptor.shm_name << ' ' << descriptor.slot_index << ' ' <<
    descriptor.sequence << ' ' << descriptor.payload_offset << ' ' <<
    descriptor.payload_size << std::endl;
}

}  // namespace

int main(int argc, char ** argv)
{
  try {
    if (argc < 2) {throw std::invalid_argument("expected a peer mode");}
    const std::string mode = argv[1];
    const bool ros = mode == "ros_publisher" || mode == "ros_subscriber";
    rclcpp::Node::SharedPtr node;
    if (ros) {
      if (argc < 3) {throw std::invalid_argument("expected a ROS topic");}
      rclcpp::init(argc, argv);
      node = std::make_shared<rclcpp::Node>("shm_transport_interop_peer");
    }
    if (mode == "ros_subscriber") {
      bool received = false;
      shm_transport::ShmSubscriberOptions options;
      options.qos = shm_transport::make_metadata_qos(true, true);
      shm_transport::ShmSubscriber<> subscriber(*node, argv[2], [&](auto bytes, auto) {
          print_bytes(bytes);
          received = true;
        }, options);
      std::cout << "READY" << std::endl;
      const auto deadline = std::chrono::steady_clock::now() + std::chrono::seconds(8);
      while (!received && std::chrono::steady_clock::now() < deadline) {
        rclcpp::spin_some(node);
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
      }
      subscriber.close();
      rclcpp::shutdown();
      return received ? 0 : 2;
    }
    shm_transport::RingBufferOptions ring_options;
    ring_options.slot_count = 3;
    ring_options.allow_resize = true;
    ring_options.name_prefix = "shm_transport_interop";
    shm_transport::ShmRingBuffer ring(ring_options);
    shm_transport::ShmHandle reader;
    std::unique_ptr<shm_transport::ShmPublisher<>> publisher;
    if (mode == "ros_publisher") {
      shm_transport::ShmPublisherOptions options;
      options.ring = ring_options;
      options.qos = shm_transport::make_metadata_qos(true, true);
      publisher = std::make_unique<shm_transport::ShmPublisher<>>(*node, argv[2], options);
    } else if (mode != "writer" && mode != "reader") {
      throw std::invalid_argument("unknown peer mode");
    }
    std::cout << "READY" << std::endl;
    std::string line;
    while (std::getline(std::cin, line)) {
      if (line == "QUIT") {break;}
      try {
        std::istringstream input(line);
        std::string command;
        input >> command;
        if (command == "WRITE" && mode != "reader") {
          std::string hex;
          input >> hex;
          const auto bytes = decode(hex);
          print_descriptor(publisher ? publisher->publish(bytes) : ring.write(bytes));
        } else if (command == "READ" && mode == "reader") {
          ShmPayload descriptor;
          input >> descriptor.shm_name >> descriptor.slot_index >> descriptor.sequence >>
          descriptor.payload_offset >> descriptor.payload_size;
          if (!input) {throw std::invalid_argument("incomplete descriptor");}
          print_bytes(reader.copy_payload(descriptor));
        } else {
          throw std::invalid_argument("invalid peer command");
        }
      } catch (const std::exception & error) {
        std::cout << "ERROR " << error.what() << std::endl;
      }
    }
    publisher.reset();
    if (ros) {rclcpp::shutdown();}
    return 0;
  } catch (const std::exception & error) {
    std::cerr << "ERROR " << error.what() << std::endl;
    if (rclcpp::ok()) {rclcpp::shutdown();}
    return 1;
  }
}
