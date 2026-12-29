# Components and Modules

```mermaid
flowchart LR
    main --> routes
    routes --> deps
    routes --> schemas
    routes --> ingest
    routes --> models
    worker --> poller
    worker --> ingest
    worker --> publisher
    poller --> codec
    ingest --> alarms
    ingest --> publisher
    ingest --> models
    models --> base
    session --> config
    simulator --> codec
```

| Module | Responsibility | Depends on |
|---|---|---|
| `config` | Typed settings from environment / `.env` | pydantic-settings |
| `logging_config` | JSON log formatter, `log_extra()` helper | stdlib |
| `db.models` | ORM entities and relationships | SQLAlchemy 2 |
| `db.session` | Lazy engine creation, session dependency | config |
| `schemas` | API contracts and validation | pydantic |
| `services.codec` | Pure functions: decode/encode registers, scaling | stdlib `struct` |
| `services.alarms` | Pure functions: alarm decision, deadband test | – |
| `services.poller` | Block planning, `PymodbusReader`, `poll_device` | codec, pymodbus |
| `services.ingest` | Persist sample, update alarms, publish | alarms, models, publisher |
| `services.retention` | Delete measurements older than `RETENTION_DAYS` | models |
| `services.publisher` | `MqttPublisher` (paho), `NullPublisher` | paho-mqtt |
| `worker` | Poll loop, backoff, online state, graceful shutdown | poller, ingest |
| `api.deps` | API-key check using constant-time comparison | config |
| `api.routes.*` | HTTP handlers | services, schemas |
| `simulator` | Demo PLC with known register map | pymodbus, codec |

## Design rules

- Business rules (`codec`, `alarms`) are **pure functions** with no I/O.
- I/O sits behind small protocols (`RegisterReader`, `Publisher`) for testability.
- Route handlers stay thin: validation in `schemas`, logic in `services`.
- No module imports from `api` except `main`.
