# Requirements and Problem Statement

## Problem

Most plants still run PLCs, drives, energy meters and flow computers that only speak
**Modbus RTU/TCP**. Their data stays locked inside the control network:

- Process values are visible on a local HMI but are not stored historically.
- Each new consumer (MES, dashboard, analytics, maintenance) opens its own Modbus
  connection, increasing load on controllers with limited connection slots.
- Raw registers need vendor-specific decoding (scaling, signed values, 32-bit word order)
  that is re-implemented and re-debugged by every team.
- Limit violations are noticed late because alarms exist only on the local panel.

## Goal

Provide a small, self-hosted **edge gateway** that reads Modbus TCP devices once,
normalises the values into engineering units, stores them, evaluates limit alarms and
redistributes the data over **MQTT** and a **REST API** to any number of consumers.

## Stakeholders

| Stakeholder | Need |
|---|---|
| Process / maintenance engineers | Trend history, alarm history, acknowledgement |
| Controls engineers | Configure devices and register maps without code changes |
| IT / data teams | Standard interfaces (MQTT, REST, SQL), containerised deployment |
| Operations | Health checks, structured logs, predictable recovery |

## Functional requirements

| ID | Requirement |
|---|---|
| FR-1 | Register Modbus TCP devices (host, port, unit id) through the API. |
| FR-2 | Define tags per device: register type, address, data type (uint16, int16, uint32, int32, float32), word order, scale, offset, unit. |
| FR-3 | Poll all enabled devices on a configurable cycle, combining adjacent registers into block reads. |
| FR-4 | Convert raw registers to engineering values (`value = raw x scale + offset`). |
| FR-5 | Store values using report-by-exception with a per-tag deadband. |
| FR-6 | Raise and clear high/low alarms with hysteresis; allow acknowledgement. |
| FR-7 | Publish values and alarm transitions to MQTT topics `<prefix>/<device>/<tag>[/alarm]`. |
| FR-8 | Query raw history and aggregates (count/min/max/avg) for a time range. |
| FR-9 | Track device online/offline state and last-seen time. |
| FR-10 | Accept manually injected samples that follow the same alarm pipeline. |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-1 | A device that goes offline must not block polling of other devices; retries use exponential backoff (max 30 s by default). |
| NFR-2 | The gateway must keep acquiring data when the MQTT broker is unavailable. |
| NFR-3 | All configuration through environment variables; no secrets in the image or repository. |
| NFR-4 | Every API call except health checks requires an API key. |
| NFR-5 | JSON structured logs to stdout for log aggregation. |
| NFR-6 | Liveness and readiness endpoints for orchestration. |
| NFR-7 | Schema changes are versioned through migrations. |
| NFR-8 | Runs on a small edge PC (2 vCPU, 2 GB RAM) for 50 devices / 2 000 tags at 1 s cycle. |
| NFR-9 | A database outage must not lose readings, within the limits of the memory buffer. |

## Out of scope

Writing to PLC registers (control), Modbus RTU over serial, OPC UA, user management
and a graphical HMI. These are listed as extensions in [architecture.md](architecture.md#extensions).
