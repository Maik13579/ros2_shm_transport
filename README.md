# ROS 2 Shared Memory Transport

A generic transport for moving binary payloads between ROS 2 processes on the
same Linux host. Payload bytes are stored in a configurable shared-memory ring;
ROS topics carry the descriptors needed to locate and validate each snapshot.
C++ and Python applications use the same wire format.

## Packages

| Package | Purpose | Documentation |
| --- | --- | --- |
| `shm_transport_interfaces` | Payload descriptors and optional diagnostics | [Interfaces](shm_transport_interfaces/README.md) |
| `shm_transport` | C++ ring writer, reader, and ROS metadata endpoints | [C++ API](shm_transport/README.md) |
| `shm_transport_py` | Python ring writer, reader, and ROS metadata endpoints | [Python API](shm_transport_py/README.md) |
| `shm_transport_cli` | Topic discovery, inspection, diagnostics, and snapshot export | [CLI](shm_transport_cli/README.md) |
| `shm_transport_tests` | C++/Python process and ROS interoperability tests | [Integration tests](shm_transport_tests/README.md) |

## Data flow

```mermaid
flowchart LR
    P[Publisher] -->|Copy payload| SHM[(Shared-memory ring)]
    P -->|ROS metadata| S[Subscriber]
    SHM -->|Validate and copy snapshot| S
    S --> C[Owned application data]
```

Publishers choose slot count, capacity, resize policy, and metadata QoS. Readers
receive owned copies that remain valid after slots are reused or the publisher
shuts down. Application-specific metadata describes how to interpret those bytes.

Each allocation has a unique name. Readers follow descriptors to a new allocation
when a publisher resizes or restarts. Overwritten snapshots are rejected rather
than reconstructed from newer bytes.

## Platform

The transport uses POSIX shared memory on little-endian Linux hosts.
Participating processes need access to the same `/dev/shm` namespace and normally
run under the same user.

## Delivery model

This is a local snapshot transport with finite retention. A descriptor identifies
one exact slot and sequence; it does not reserve that slot for a subscriber.
Reliable metadata delivery cannot recover payloads that have already been
replaced. Retained metadata supports late subscribers while its publisher and
referenced allocation remain available.

Each slot has an odd sequence during a write and an even sequence when complete.
Readers check the sequence before and after copying and reject snapshots changed
during the copy. Writers do not wait for readers. Each successful reception owns
its copied storage. Package documentation describes snapshot validation, ownership,
configuration, and error handling in detail.

## License and maintainer

Apache License 2.0. See [LICENSE](LICENSE).

Maintainer: Maik Knof.
