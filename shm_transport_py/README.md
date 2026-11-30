# shm_transport_py

Python shared-memory payload transport for ROS 2. The package uses the same
little-endian wire format and sequence-check protocol as the C++ library. Payloads accept
contiguous Python buffer-protocol objects, including `bytes`, `bytearray`,
`memoryview`, and `array.array`.

## Dependencies

Declare the runtime dependencies in your ROS package:

```xml
<exec_depend>shm_transport_py</exec_depend>
<exec_depend>shm_transport_interfaces</exec_depend>
```

The package uses the Python standard library, `rclpy`, and the generated generic
interfaces. NumPy is optional application code, not a transport dependency.

## Writing and reading bytes

```python
from shm_transport_py import RingBufferOptions, ShmHandle, ShmRingBuffer

options = RingBufferOptions(slot_count=4, slot_size_bytes=1024 * 1024,
                            allow_resize=True, name_prefix='robot_payload')

with ShmRingBuffer(options) as writer, ShmHandle() as reader:
    descriptor = writer.write(bytes([0, 127, 128, 255]))
    received = reader.copy_payload(descriptor)

# received is an owned, immutable bytes object.
assert received == bytes([0, 127, 128, 255])
```

`RingBufferOptions` defaults to eight slots, capacity inferred from the first
write, resizing disabled, and the prefix `ros2_shm`. Capacity is a positive number
of bytes after allocation; an empty first write allocates capacity one. Invalid
options and sizes exceeding platform limits are rejected before allocation.

With resizing enabled, an oversized payload creates a new allocation with a new
name. Readers follow the new descriptor rather than reusing a mapping for a
different object.

## Inspecting an allocation

```python
from shm_transport_py import inspect_allocation

info = inspect_allocation(descriptor.shm_name)
print(info.protocol_version, info.slot_count, info.slot_size_bytes, info.total_size_bytes)
```

`inspect_allocation()` validates the immutable allocation header through a read-only mapping, then closes it. It returns a frozen `AllocationInfo` containing the name, protocol version, slot count, slot capacity, and total allocated bytes. It does not copy payloads, validate slot sequences, or unlink allocations. An unavailable or invalid allocation raises `ShmFrameInvalid`.

## ROS publisher and subscriber

A publisher using the generic descriptor type:

```python
import rclpy
from rclpy.node import Node
from shm_transport_py import RingBufferOptions, ShmPublisher, make_metadata_qos

rclpy.init()
node = Node('payload_producer')

try:
    with ShmPublisher(node, '/payload',
                      options=RingBufferOptions(slot_count=4),
                      qos_profile=make_metadata_qos(reliable=True, transient_local=True)) as pub:
        pub.publish(bytes([1, 2, 3]))
        rclpy.spin(node)  # Keep the retained descriptor and allocation available.
finally:
    node.destroy_node()
    rclpy.shutdown()
```

A subscriber in another process:

```python
import rclpy
from rclpy.node import Node
from shm_transport_py import ShmSubscriber, make_metadata_qos

rclpy.init()
node = Node('payload_consumer')

def receive(data, metadata):
    print(f'Received {len(data)} bytes at sequence {metadata.sequence}')

try:
    with ShmSubscriber(node, '/payload', receive,
                       qos_profile=make_metadata_qos(reliable=True, transient_local=True)) as sub:
        rclpy.spin(node)
finally:
    node.destroy_node()
    rclpy.shutdown()
```

The publisher writes the payload before sending metadata. The subscriber validates
the descriptor and copies its snapshot before calling `receive(data, metadata)`.
Invalid or overwritten snapshots increase `sub.rejected_count` and do not invoke
the callback. Successful receptions increase `sub.received_count`.

Publisher counters are `pub.published_count` and `pub.rejected_count`. Application
callback exceptions propagate to the executor. Publisher allocation properties
`is_open`, `shm_name`, `slot_count`, `slot_size`, and `total_size` support application
diagnostics.

### Application metadata

A custom metadata message must contain a
`shm_transport_interfaces/ShmPayload payload` field. Select its type at endpoint
construction:

```python
from your_interfaces.msg import ShmSample

with ShmPublisher(node, '/samples', ShmSample, qos_profile=qos) as pub:
    metadata = ShmSample()
    metadata.width = width
    metadata.height = height
    metadata.encoding = 'mono8'
    pub.publish(pixel_bytes, metadata)

with ShmSubscriber(node, '/samples', receive_sample, ShmSample,
                   qos_profile=qos, callback_group=callback_group) as sub:
    rclpy.spin(node)
```

The transport fills `metadata.payload`. The receiving application interprets the
other fields and reconstructs its own message or data object.

### Optional NumPy interpretation

```python
import numpy as np

def receive_sample(data, metadata):
    image = np.frombuffer(data, dtype=np.uint8).reshape(metadata.height, metadata.width)
    process(image)
```

This view references the owned received `bytes`, not a reusable SHM slot. It is
read-only and remains valid while its backing bytes are retained.

## Delivery and resource management

Base topics gain the suffix `/_shm`; an explicit metadata topic with that suffix
is accepted. QoS defaults to best effort, volatile, and `KEEP_LAST(1)`. Configure
reliable, transient-local QoS on both endpoints for late subscribers.

Slots provide finite snapshot retention. Reliable metadata does not preserve an
already overwritten slot. Retained descriptors also require the publisher's
allocation to remain available.

Writers mark slot sequences odd while writing and even when complete. Readers
check the sequence and size before and after copying and reject changed snapshots.
Writers do not wait for readers. No SHM-backed view is returned to application
callbacks.

Use context managers or call `close()` explicitly before destroying the owning
node. Ring `close()` permits later writes to create a fresh allocation. Closing a
ROS endpoint is terminal. Subscribers never unlink the publisher's allocation.

```python
from shm_transport_py import ShmFrameInvalid

try:
    data = reader.copy_payload(descriptor)
except ShmFrameInvalid:
    # The application can wait for its next complete snapshot.
    pass
```
