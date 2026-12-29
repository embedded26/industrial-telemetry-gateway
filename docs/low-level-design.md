# Low-Level Design

## Package layout

```
src/telemetry_gateway/
├── config.py            Settings (pydantic-settings, env driven)
├── logging_config.py    JSON log formatter
├── main.py              FastAPI app factory, middleware, error handler
├── worker.py            Acquisition loop (Worker class, signal handling)
├── simulator.py         Modbus TCP demo PLC
├── schemas.py           Request/response models and validation
├── api/
│   ├── deps.py          API-key authentication
│   └── routes/          health.py, devices.py, tags.py
├── db/
│   ├── base.py          Declarative base
│   ├── models.py        Device, Tag, Measurement, Alarm
│   └── session.py       Engine / session factory
└── services/
    ├── codec.py         Register decode/encode, scaling
    ├── poller.py        Block planning, Modbus reader, poll_device
    ├── alarms.py        Alarm decision + deadband functions (pure)
    ├── ingest.py        Storage, alarms, publishing for a batch
    ├── retention.py     Deletes expired measurements
    └── publisher.py     MQTT / null publisher
```

## Class diagram

```mermaid
classDiagram
    class Worker {
        +run() async
        +run_cycle() int
        +stop()
        -_states: dict~int, DeviceState~
    }
    class DeviceState {
        +host, port
        +reader: RegisterReader
        +backoff, next_try
        +tag_errors: dict
    }
    class RegisterReader {
        <<protocol>>
        +connect() bool
        +read(type, address, count, unit) list~int~
        +close()
    }
    class PymodbusReader
    class IngestService {
        +ingest(tag, value, ts) bool
        +ingest_batch(samples) int
    }
    class Publisher {
        <<protocol>>
        +publish(topic, payload)
        +close()
    }
    class MqttPublisher
    class NullPublisher
    RegisterReader <|.. PymodbusReader
    Publisher <|.. MqttPublisher
    Publisher <|.. NullPublisher
    Worker --> DeviceState : per device
    DeviceState --> RegisterReader
    Worker --> IngestService
    IngestService --> Publisher
```

`RegisterReader` and `Publisher` are protocols, so tests inject fakes and the worker can
later support other transports (e.g. Modbus RTU) without changing the cycle logic.

## Register decoding

| Type | Registers | Python struct |
|---|---|---|
| uint16 | 1 | `>H` |
| int16 | 1 | `>h` |
| uint32 | 2 | `>I` |
| int32 | 2 | `>i` |
| float32 | 2 | `>f` (IEEE 754) |

Registers are concatenated big-endian. With `word_order = little` the two 16-bit words are
swapped first (common "CDAB" layout). Engineering value = `raw * scale + offset`.

## Block planning algorithm

1. Split tags by register type (holding, input).
2. Sort by address.
3. Extend the current block while the gap to the next tag is ≤ 4 registers and the block
   stays ≤ 120 registers; otherwise start a new block.

Complexity is O(n log n) per device; the plan is rebuilt every cycle so tag edits apply
without a restart.

## Alarm state machine (per tag and kind)

```mermaid
stateDiagram-v2
    [*] --> Normal
    Normal --> Active: value > high (or < low)
    Active --> Active: value still beyond limit - hysteresis
    Active --> Normal: value <= high - hysteresis (or >= low + hysteresis)
    Active --> Active: acknowledged (flag only)
```

`alarms.evaluate()` is a pure function: given the value, limits, hysteresis and the set of
currently active kinds, it returns which kind to raise and which to clear. This keeps the
logic fully unit-testable.

## Backoff

On failure: `delay = min(max_backoff, max(poll_interval, previous * 2))`. The device is
skipped until `loop.time() >= next_try`. A successful read resets the backoff, and so does
editing the device's address.

## Statements per device

Each device costs a fixed number of SQL statements per cycle, whatever its tag count: previous
values (only for tags with a deadband), active alarms, the device update, and one insert each
for new measurements and alarms. Messages are published after the commit.

## Request handling

Each HTTP request passes through a middleware that assigns/propagates `X-Request-ID`,
measures latency and writes one JSON log line. Unhandled exceptions return a generic
500 body (no stack traces to clients) and are logged with the traceback.
