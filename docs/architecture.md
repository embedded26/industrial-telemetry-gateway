# System Architecture (High-Level Design)

## Context

```mermaid
flowchart LR
    subgraph OT["Control network (OT)"]
        PLC1[PLC / drive / meter<br/>Modbus TCP]
        PLC2[PLC / drive / meter<br/>Modbus TCP]
    end
    subgraph EDGE["Edge gateway (this project)"]
        W[Acquisition worker]
        API[REST API]
        DB[(PostgreSQL)]
        MQ[[MQTT broker]]
    end
    subgraph IT["Consumers (IT)"]
        DASH[Dashboards]
        MES[MES / ERP]
        ANA[Analytics]
    end
    PLC1 -- polled --> W
    PLC2 -- polled --> W
    W --> DB
    W --> MQ
    API --> DB
    MQ --> DASH
    MQ --> ANA
    API --> MES
```

The gateway sits at the boundary between the control network and the IT network. It is
the **only** component that talks Modbus to the field devices; every consumer reads from
the gateway instead.

## Containers

```mermaid
flowchart TB
    subgraph compose["docker compose"]
        api["api<br/>FastAPI + Uvicorn<br/>:8000"]
        worker["worker<br/>asyncio poll loop"]
        db[("db<br/>PostgreSQL 16")]
        mqtt[["mqtt<br/>Eclipse Mosquitto 2"]]
        sim["simulator<br/>Modbus TCP server :5020<br/>(demo only)"]
    end
    worker -- "Modbus TCP" --> sim
    worker -- "SQL" --> db
    worker -- "MQTT QoS 1" --> mqtt
    api -- "SQL" --> db
```

| Container | Responsibility | Scales |
|---|---|---|
| `api` | Configuration (devices, tags), history queries, alarm management, health | Horizontally (stateless) |
| `worker` | Polling, decoding, deadband, alarm evaluation, publishing | One per device group |
| `db` | Configuration and time-series storage | Vertically; TimescaleDB optional |
| `mqtt` | Fan-out of live values to many subscribers | Broker clustering if needed |
| `simulator` | Synthetic PLC for demos and tests | n/a |

## Data flow for one poll cycle

```mermaid
sequenceDiagram
    autonumber
    participant W as Worker
    participant P as PLC (Modbus TCP)
    participant I as IngestService
    participant DB as PostgreSQL
    participant M as MQTT
    W->>DB: load enabled devices + tags
    par each device, concurrently (skipped while in backoff)
        W->>P: Read Holding Registers (block)
        P-->>W: registers
        W->>W: decode + scale per tag
        W->>I: ingest_batch(samples)
        I->>DB: previous values and active alarms (one query each)
        I->>I: apply deadbands, evaluate high/low with hysteresis
        I->>DB: one commit: measurements, alarms, device.online, last_seen
        I->>M: publish <prefix>/<device>/<tag> and .../alarm
    end
```

## Key design choices

- **Separate API and worker processes.** Acquisition timing is not disturbed by API load,
  and the API can be restarted without losing samples. See [ADR-0001](adr/0001-separate-api-and-worker.md).
- **Report-by-exception with deadband.** Cuts storage and network traffic by 70-95 % on slow
  process values. See [ADR-0002](adr/0002-deadband-and-hysteresis.md).
- **MQTT for live data, REST + SQL for history.** See [ADR-0003](adr/0003-mqtt-for-distribution.md).
- **Samples wait in memory while the database is down.** See [ADR-0004](adr/0004-buffer-samples-in-memory.md).
- **Concurrent devices, one transaction each.** A slow device or a failed write stays with
  the device that caused it. Devices that share a host and port, such as units behind a serial
  gateway, take turns, because the gateway handles one request at a time. A cycle waits for answers
  until the next one is due. A poll that takes longer goes on, and its device joins again
  when it ends. After five minutes it is given up and counts as a failed poll.
- **Block reads.** Adjacent addresses are merged (gap ≤ 4, max 120 registers) so a device with
  20 tags is usually read with 1-3 requests instead of 20.

## Failure handling

| Failure | Behaviour |
|---|---|
| Device unreachable | Marked offline, exponential backoff from poll interval to 30 s; other devices unaffected |
| Modbus exception 1, 2 or 3 (request refused) | The block is read again tag by tag; only the refused tags have no value, and the device stays online |
| Any other Modbus exception | Treated as communication failure for that cycle |
| Undecodable, NaN or infinite value | That sample is dropped and logged when the fault appears or changes; other tags are stored |
| MQTT broker down | Paho reconnects in the background; storage continues |
| Device address edited | A new client is used from the next cycle; the old backoff is dropped |
| Database down | Cycle logs an error and retries next cycle; `/health/ready` returns 503 |
| Worker crash | Container `restart: unless-stopped`; state is rebuilt from the database |
| Worker stopped for longer | The API shows its devices as offline about five minutes after they were last seen |
| Manual sample older than the newest value or alarm of its tag | It completes the history and leaves the alarms alone |

## Extensions

Write-back with permission checks, Modbus RTU via serial gateway, OPC UA server facade,
TimescaleDB hypertables with continuous aggregates, Sparkplug B payloads, and per-site
TLS certificates for MQTT.
