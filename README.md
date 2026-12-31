# Industrial Telemetry Gateway

[![CI](https://github.com/embedded26/industrial-telemetry-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/embedded26/industrial-telemetry-gateway/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/embedded26/industrial-telemetry-gateway/badge)](https://scorecard.dev/viewer/?uri=github.com/embedded26/industrial-telemetry-gateway)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

An edge gateway that reads **Modbus TCP** PLCs, drives and meters once, converts raw
registers into engineering values, stores them in **PostgreSQL**, evaluates **limit
alarms**, and redistributes everything over **MQTT** and a **REST API**.

## The problem

Plant data is often locked inside controllers that only speak Modbus. Every new consumer
(dashboard, MES, analytics) opens its own connection, re-implements register decoding and
adds load to PLCs with limited connection slots. Alarms exist only on the local HMI and
history is not kept.

## What this project does

- Polls many Modbus TCP devices concurrently with **block reads** of adjacent registers.
- Decodes `uint16`, `int16`, `uint32`, `int32`, `float32` with configurable **word order**,
  **scale** and **offset**.
- Stores values with **report-by-exception** (per-tag deadband).
- Raises and clears **high/low alarms with hysteresis**; alarms can be acknowledged.
- Publishes live values and alarm events to MQTT: `plant/telemetry/<device>/<tag>`.
- REST API for devices, tag maps, history, aggregates and alarms (OpenAPI at `/docs`).
- Handles offline devices with **exponential backoff** without affecting other devices.
- Includes a **Modbus PLC simulator** so the full stack runs without hardware.

```mermaid
flowchart LR
    PLC[Modbus TCP devices] --> W[Worker<br/>poll, decode, deadband, alarms]
    W --> DB[(PostgreSQL)]
    W --> MQ[[MQTT]]
    API[REST API] --> DB
    MQ --> C1[Dashboards / analytics]
    API --> C2[MES / scripts]
```

## Quick start

Requirements: Docker with Compose, Bash.

```bash
git clone https://github.com/embedded26/industrial-telemetry-gateway.git
cd industrial-telemetry-gateway
./entry.sh up      # generates .env with random secrets, builds and starts everything
./entry.sh seed    # registers the simulated PLC and 5 tags
```

- API docs: http://localhost:8000/docs (use `API_KEY` from `.env` with **Authorize**)
- Live data: `./entry.sh mqtt-sub`
- Logs: `./entry.sh logs worker`

Within a minute the simulator pushes `motor_temp` above its limit and you will see an
alarm in `GET /api/v1/alarms`.

## entry.sh commands

| Command | Description |
|---|---|
| `setup` | Create `.env` and a local virtualenv |
| `up` / `down` / `restart` / `ps` / `logs` | Manage the Docker stack |
| `seed` | Register the demo device and tags |
| `health` | Call the health endpoints |
| `dev` | Run the API locally with SQLite and auto-reload |
| `simulate` / `worker` | Run simulator or worker locally |
| `test` / `lint` / `format` | Quality checks |
| `backup` / `restore` | Write the database to a file, or replace it with one |
| `lock` | Update the pinned package versions |
| `clean` | Remove containers, stored data and caches |

## Project structure

```
├── src/telemetry_gateway/   Application code (API, worker, services, DB models)
├── migrations/              Alembic database migrations
├── tests/                   Unit and integration tests
├── docs/                    Architecture, design, API, operations docs
├── docker/                  Entrypoint and Mosquitto config
├── scripts/                 Demo seeding
├── docker-compose.yml       db, mqtt, api, worker, simulator
├── Dockerfile               Multi-stage, non-root image with health check
└── entry.sh                 Single entry point for all workflows
```

## Documentation

Start at [docs/README.md](docs/README.md): requirements, architecture, low-level design,
database (ER diagram), API, deployment, testing, security and runbook, plus ADRs.

## Tech stack

Python 3.15, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, pymodbus, paho-mqtt,
Eclipse Mosquitto, Docker, GitHub Actions, pytest, ruff.

## License

MIT, see [LICENSE](LICENSE).
