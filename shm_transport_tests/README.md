# shm_transport_tests

C++ and Python interoperability fixtures for shared-memory payload exchange.
The C++ peer exposes a small line-oriented control protocol so a Python process
can drive a writer or reader while payload bytes remain in shared memory.

## Peer modes

| Mode | Role |
| --- | --- |
| `writer` | Write payload bytes and return their SHM descriptors |
| `reader` | Read the exact snapshot identified by a descriptor |
| `ros_publisher` | Publish descriptors over a ROS topic after writing payloads |
| `ros_subscriber` | Receive a descriptor over ROS and copy its payload |

## Control protocol

The peer announces readiness with `READY`. A writer accepts hexadecimal payloads:

```text
WRITE 00017fff
```

Its response describes the stored snapshot:

```text
OK <shm_name> <slot_index> <sequence> <payload_offset> <payload_size>
```

A reader accepts that descriptor:

```text
READ <shm_name> <slot_index> <sequence> <payload_offset> <payload_size>
```

It returns `DATA <hexadecimal bytes>` for an available snapshot or `ERROR <reason>`
when the descriptor cannot be accepted. A single `-` represents an empty payload.
`QUIT` requests normal shutdown and releases writer-owned allocations.

The Python fixture manages peer lifetime and keeps each exchange associated with
its descriptor. ROS modes use normal metadata publishers and subscriptions.

## CLI integration

The CLI coverage invokes the installed `ros2 shm_topic` command in separate processes. C++ and Python producers supply real descriptors and allocations. Scenarios cover hidden-topic discovery, custom metadata, retained and volatile delivery, mixed publisher QoS, payload export, stale and unavailable snapshots, measured rates, bounded discovery failures, and interruption cleanup.
