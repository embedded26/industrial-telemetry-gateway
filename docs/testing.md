# Testing Strategy

## Pyramid

```mermaid
flowchart TB
    E2E["End-to-end (manual / CI optional)<br/>compose stack + simulator + seed"]
    INT["Integration tests<br/>API with SQLite, worker cycle with fake reader"]
    UNIT["Unit tests<br/>codec, alarms, block planning, backoff"]
    E2E --> INT --> UNIT
```

| Level | Files | What is covered |
|---|---|---|
| Unit | `test_codec.py`, `test_alarms.py`, `test_poller.py` | All data types and word orders, error cases, alarm raise/clear/hysteresis, deadband, block merging, refused registers, silent devices, backoff |
| Integration | `test_api.py`, `test_worker.py`, `test_simulator.py` | Auth, CRUD, validation, conflict handling, alarm lifecycle through the API, worker storing and publishing, offline handling, concurrency, fault isolation, statement count, the real Modbus client against the simulator |
| End-to-end | `./entry.sh up && ./entry.sh seed` | Real Modbus traffic from the simulator into PostgreSQL and MQTT |

## Running

```bash
./entry.sh test                 # pytest with coverage, JUnit XML in reports/
./entry.sh test -k alarms       # subset
./entry.sh lint                 # ruff lint + format check
```

Tests use a temporary SQLite database created fresh for each test, so they need no
external services and run in a few seconds.

## Test doubles

- `FakeReader` implements `RegisterReader` with an in-memory register map and a
  failure switch.
- `RecordingPublisher` (in `test_worker.py`) records published messages for assertions.
- Database outages are simulated by replacing the worker's session factory.

## End-to-end verification

1. `./entry.sh up && ./entry.sh seed`
2. After ~60 s, `GET /api/v1/tags/3/aggregate` shows a growing `count`.
3. The simulator raises motor temperature for 10 s every minute, so `GET /api/v1/alarms`
   shows a `high` alarm on `motor_temp` that is raised and later cleared.
4. `./entry.sh mqtt-sub` shows live messages.

## CI

`.github/workflows/ci.yml` runs lint and tests on every push / pull request, uploads JUnit
and coverage reports, builds the Docker image and validates the compose file.

## Simulated equipment

CI starts the whole stack with the simulated PLC. It stops the database for 20 seconds and expects the
readings of that time afterwards, then stops the PLC and expects the readings to continue.

## PostgreSQL

The suite uses SQLite by default. CI also runs it on PostgreSQL 16, the deployed database,
and checks that the migrations match the models. To do the same locally, point
`TEST_DATABASE_URL` at an empty throwaway database, because the tests drop every table:

```bash
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/scratch ./entry.sh test
```
