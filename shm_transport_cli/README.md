# shm_transport_cli

Inspect shared-memory ROS topics with `ros2 shm_topic`. The CLI reads ROS metadata and uses `shm_transport_py` to inspect allocations or copy validated snapshots. It handles `ShmPayload` and any message with a `payload` field of that type.

The generated interface package for a custom metadata type must be installed and sourced. Its sensor, navigation, or application transport implementation is not required. Payloads are displayed as bytes; their application-specific meaning is not inferred.

## Commands

```bash
ros2 shm_topic list -t
ros2 shm_topic info /map
ros2 shm_topic echo /map --once
ros2 shm_topic hz /camera/image
ros2 shm_topic hz /camera/image --validate --duration 5
ros2 shm_topic bw /camera/image --duration 5
ros2 shm_topic check /map --count 10
ros2 shm_topic dump /map --output ./map_snapshot
```

| Command | Behavior |
| --- | --- |
| `list` | Discover SHM metadata topics, including hidden topics; `-t` shows types |
| `info` | Show graph endpoints, selected QoS, and observed allocation headers |
| `echo` | Show metadata and a validated payload preview |
| `hz` | Measure metadata arrival rate; `--validate` also measures validated snapshot rate |
| `bw` | Measure successfully copied payload bytes per second |
| `check` | Count valid and rejected snapshot reads and report the last failure |
| `dump` | Export one validated payload and its matching metadata |

Both `/map` and `/map/_shm` select the metadata topic `/map/_shm`. An explicitly remapped metadata topic can also be selected by its actual name. `list` prints actual metadata topic names. A `/_shm` topic whose interface cannot be loaded is marked unverified; the suffix alone does not prove its type is supported.

Topic arguments support shell tab completion using ROS 2 discovery. Suggestions include SHM base names, actual metadata topic names, and remapped metadata topics, including hidden topics.

Use `--type package/msg/Metadata` when a topic has several supported message types. Unsupported types and missing interfaces produce actionable errors. Discovery uses the current ROS environment and includes hidden metadata topics automatically.

## Echo and field selection

```bash
ros2 shm_topic echo /camera/image --metadata-only --once
ros2 shm_topic echo /map --once --format bytes --truncate-length 16
ros2 shm_topic echo /map --once --field metadata.header.frame_id
ros2 shm_topic echo /map --once --full-length
```

Output consists of YAML documents. `metadata` contains the complete metadata message, with strings and arrays bounded by `--truncate-length` (default 64). A validated read additionally includes `payload`, `payload_size_bytes`, `payload_format`, and `payload_truncated`. Hexadecimal is the default payload format; `--format bytes` prints unsigned byte values. `--field` selects a dotted path in this output, including numeric list indices. `--full-length` disables truncation. `--metadata-only` does not access shared memory.

## QoS and observation periods

```bash
ros2 shm_topic echo /map --once --qos-durability transient_local
ros2 shm_topic check /camera/image --duration 5 \
  --qos-reliability best_effort --qos-durability volatile
```

Automatic QoS is chosen from publishers visible at subscription creation. Reliability is reliable only when all publishers offer it; durability is transient local only when all offer it. Mixed endpoints therefore select best effort and/or volatile. Volatile subscriptions do not request retained snapshots. The metadata queue depth defaults to ten. Explicit `--qos-reliability`, `--qos-durability`, and `--qos-depth` override these choices. Restart a monitor or use explicit QoS when publisher policies change.

`--timeout` defaults to five seconds for discovery and for periods without a usable observation. `--duration` measures from the first received metadata message. `--count` limits received metadata messages, including rejected snapshots. `echo --once` and `dump` wait for a successful observation. `info` observes allocation headers for one second by default; `check` observes for five seconds by default. `hz`, `bw`, and `echo` continue until a limit, timeout, or Ctrl+C. Rate monitors print a report every `--interval` seconds and a final report.

`info` reads validated allocation headers without copying cell or sensor data. Header availability is not proof that a particular snapshot remains readable. It reports allocation observations separately from ROS publisher endpoint information.

## Interpreting diagnostics

Metadata rate and successful snapshot rate are separate measurements. Rates require at least two observations; otherwise the rate is `null`. Payload bandwidth is copied bytes divided by the observation time and is not DDS network bandwidth. Copy durations measure only the core reader call, not publication-to-reception latency.

Counters describe this CLI reader. A rejected snapshot does not establish that another subscriber lost data. `check` exits unsuccessfully if any observed snapshot was rejected or no valid snapshot was obtained. Unavailable allocations, stale descriptors, and concurrent overwrites are reported using the core reader's error messages. A rejected read does not stop later reads.

The reader keeps at most sixteen mappings and sixteen per-allocation statistics records, releasing the least recently used entries. Publisher restarts, resizing, and several publishers on one topic therefore remain bounded. Retained descriptors require the referenced allocations to remain available.

## Snapshot export

```bash
ros2 shm_topic dump /map --output ./map_snapshot
```

This creates `map_snapshot.bin` and `map_snapshot.yaml`. The YAML contains the full, untruncated metadata message, message type, metadata topic, byte count, and SHA-256 digest of the binary payload. Both files describe the same successfully validated snapshot. Existing output files are refused. These are inspection artifacts; the saved descriptor does not keep the publisher's allocation alive.

Successful operations return zero. Invalid arguments, unsupported interfaces, timeouts, rejected `check` observations, and file errors return nonzero. Ctrl+C releases mappings and ROS resources and returns 130.
