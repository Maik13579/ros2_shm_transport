# shm_transport_interfaces

ROS 2 interfaces for identifying shared-memory payload snapshots and reporting
transport diagnostics. The package depends on standard ROS interface tooling and
`std_msgs`; payload interpretation belongs to the application.

## ShmPayload

```text
string shm_name
uint32 slot_index
uint64 sequence
uint64 payload_offset
uint64 payload_size
```

| Field | Meaning |
| --- | --- |
| `shm_name` | Unique POSIX shared-memory object name, beginning with `/` |
| `slot_index` | Zero-based ring slot |
| `sequence` | Nonzero even sequence identifying a completed write |
| `payload_offset` | Byte offset from the beginning of the mapped object |
| `payload_size` | Number of valid payload bytes, including zero for an empty snapshot |

A descriptor carries no payload bytes. Ring layout and capacity are stored in the
shared-memory header. Readers validate that the descriptor's offset belongs to
its advertised slot and that its sequence and size match the slot header.

A descriptor is valid only while its snapshot is available. Copying a descriptor,
retaining it in DDS, or recording it does not preserve the referenced payload.

## Application metadata

Embed the descriptor in a field named `payload`:

```text
# your_interfaces/msg/ShmSample.msg
std_msgs/Header header
shm_transport_interfaces/ShmPayload payload
uint32 width
uint32 height
string encoding
```

The transport publishes this metadata type. The application supplies and
interprets fields such as dimensions, encoding, timestamps, or coordinate frames.

C++ construction:

```cpp
#include <shm_transport_interfaces/msg/shm_payload.hpp>
#include <your_interfaces/msg/shm_sample.hpp>

your_interfaces::msg::ShmSample metadata;
metadata.header.frame_id = "sample_frame";
metadata.width = 640;
metadata.height = 480;
metadata.encoding = "mono8";
// ShmPublisher fills metadata.payload after writing the bytes.
```

Python construction:

```python
from your_interfaces.msg import ShmSample

metadata = ShmSample()
metadata.header.frame_id = 'sample_frame'
metadata.width = 640
metadata.height = 480
metadata.encoding = 'mono8'
# ShmPublisher fills metadata.payload after writing the bytes.
```

## ShmTransportStatus

An optional diagnostics message with:

- `header`: timestamp and optional frame supplied by the owner.
- `metadata_topic`: the ROS metadata topic.
- `payload`: a descriptor for the snapshot being reported.
- `slot_count`, `slot_size_bytes`, `total_size_bytes`: allocation dimensions.
- `published_messages`, `rejected_messages`: owner-supplied counters.
- `initialized`, `message`: current state and explanatory text.

No diagnostic publisher or topic is created implicitly. Applications choose the
publication rate, counter meanings, and reporting policy.

## Inspecting interfaces

Inspect the generated interfaces:

```bash
ros2 interface show shm_transport_interfaces/msg/ShmPayload
ros2 interface show shm_transport_interfaces/msg/ShmTransportStatus
```
