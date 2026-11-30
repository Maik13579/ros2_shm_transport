# shm_transport

C++17 shared-memory payload transport for ROS 2. The library provides a ring
writer, a reader with a cached read-only mapping, and templated ROS metadata
publisher/subscriber wrappers. Application payloads are opaque bytes.

## Writing and reading bytes

```cpp
#include <cstdint>
#include <vector>
#include <shm_transport/shm_handle.hpp>
#include <shm_transport/shm_ring_buffer.hpp>

shm_transport::RingBufferOptions options;
options.slot_count = 4;
options.slot_size_bytes = 1024 * 1024;
options.allow_resize = true;
options.name_prefix = "robot_payload";

shm_transport::ShmRingBuffer writer(options);
shm_transport::ShmHandle reader;

const std::vector<std::uint8_t> source{0, 127, 128, 255};
const auto descriptor = writer.write(source);
const auto received = reader.copy_payload(descriptor);
// received owns its storage and remains valid after writer.close().
```

`write(const uint8_t *, size_t)` accepts existing contiguous application storage
without an intermediate vector. A null pointer is valid only for a zero-length
payload. Writes return a descriptor only after the slot is complete.

### Ring configuration

| Option | Default | Behavior |
| --- | --- | --- |
| `slot_count` | `8` | Positive number of retained slots |
| `slot_size_bytes` | `0` | Capacity per slot; zero infers it from the first write |
| `allow_resize` | `false` | Allow a larger payload to allocate a larger ring |
| `name_prefix` | `ros2_shm` | 1–80 ASCII letters, digits, or underscores |

An empty first payload creates a one-byte capacity. A configured capacity is
retained until growth is necessary. Rings grow when enabled and do not shrink
between writes. Invalid dimensions and size arithmetic overflow are rejected
before allocation. An oversized write with resizing disabled leaves the previous
snapshot intact.

## ROS publisher and subscriber

The following example uses `ShmPayload` directly as the metadata message:

```cpp
#include <rclcpp/rclcpp.hpp>
#include <shm_transport/shm_publisher.hpp>
#include <shm_transport/shm_subscriber.hpp>

auto producer = std::make_shared<rclcpp::Node>("payload_producer");
auto consumer = std::make_shared<rclcpp::Node>("payload_consumer");

shm_transport::ShmPublisherOptions pub_options;
pub_options.ring.slot_count = 4;
pub_options.qos = shm_transport::make_metadata_qos(true, true);
shm_transport::ShmPublisher<> publisher(*producer, "/payload", pub_options);

shm_transport::ShmSubscriberOptions sub_options;
sub_options.qos = shm_transport::make_metadata_qos(true, true);
shm_transport::ShmSubscriber<> subscriber(
  *consumer, "/payload",
  [](std::vector<std::uint8_t> bytes,
     shm_transport_interfaces::msg::ShmPayload::ConstSharedPtr metadata) {
    // Consume or retain the owned bytes. metadata identifies this exact snapshot.
    (void)bytes;
    (void)metadata;
  }, sub_options);

publisher.publish(std::vector<std::uint8_t>{1, 2, 3});
rclcpp::spin(consumer);
```

Call `rclcpp::init()` before constructing nodes and `rclcpp::shutdown()` during
application teardown. The subscriber node must be serviced by an executor.

### Application metadata

Use a ROS metadata type containing a `ShmPayload payload` field:

```cpp
shm_transport::ShmPublisher<your_interfaces::msg::ShmSample> publisher(
  *node, "/samples", pub_options);

your_interfaces::msg::ShmSample metadata;
metadata.header.stamp = node->now();
metadata.width = width;
metadata.height = height;
metadata.encoding = "mono8";
publisher.publish(bytes.data(), bytes.size(), metadata);
```

The corresponding `ShmSubscriber<your_interfaces::msg::ShmSample>` callback
receives `std::vector<uint8_t>` and `ShmSample::ConstSharedPtr`. Message-specific
adapters can reconstruct application objects and move the owned vector into them.
The core does not serialize application data into a second payload format.

### Topics and QoS

A base topic `/samples` resolves to `/samples/_shm`. An explicit metadata topic
ending in `/_shm` is also accepted. ROS remapping and namespaces apply normally.

`make_metadata_qos(reliable, transient_local, depth)` uses `KEEP_LAST` with a
positive depth. Defaults are best effort, volatile, and depth one. For retained
state, configure reliable, transient-local QoS on both endpoints, as above.

The publisher must remain alive and retain the referenced allocation. DDS history
holds descriptors, not a copy or reservation of every referenced SHM slot.

### Lifecycle nodes and callback groups

Constructors accept node references, including `rclcpp_lifecycle::LifecycleNode`.
The publisher retains the node's concrete publisher type and therefore its
activation behavior. The owner controls when lifecycle resources are created,
activated, and closed.

Subscriptions can use the owner's callback group:

```cpp
sub_options.subscription_options.callback_group = callback_group;
shm_transport::ShmSubscriber<> subscriber(
  *lifecycle_node, "/payload", callback, sub_options);
```

Successful and rejected receptions are exposed through `received_count()` and
`rejected_count()`. Publishers expose `published_count()` and `rejected_count()`.
Publisher allocation details are available through `is_open()`, `shm_name()`,
`slot_count()`, `slot_size()`, and `total_size()` for application diagnostics.
Subscriber callbacks may call `close()`. Application callback exceptions propagate
to the executor; stale SHM descriptors are dropped before callbacks are invoked.

## Ownership, synchronization, and errors

- Writers own their allocations and unlink them on `close()` or destruction.
- Readers own read-only mappings and never unlink publisher allocations.
- Every allocation uses an exclusive, random POSIX object name and permissions
  `0600`. Resizing creates a new object and retires the old name.
- Header and slot validation reject unsupported layouts, forged offsets, invalid
  dimensions, incomplete writes, and overwritten snapshots.
- Writers mark a slot sequence odd, copy bytes, then publish an even sequence.
  Readers check the slot sequence and size before and after copying; changed
  snapshots are rejected. Writers do not wait for readers of any slot.
- Ring and reader operations are protected against concurrent calls in one
  process. Each allocation has one writer owner. Create endpoints after `fork()`
  rather than sharing live writer or reader objects across a fork.

A slot is not leased by delivering its descriptor. If a slow subscriber misses a
snapshot, it can receive a later complete snapshot. Applications decide whether
retaining the last accepted sample is appropriate.

`ShmHandle::copy_payload()` throws `ShmFrameInvalid` when a snapshot cannot be
accepted. Writers throw standard exceptions for configuration, capacity, and
system errors. A failed resize preserves the active allocation.

Ring `close()` is idempotent and permits a subsequent write to allocate a new ring.
ROS endpoint `close()` is terminal. Explicitly close endpoints during their owner's
teardown; copies already delivered to application code remain valid.
