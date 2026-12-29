# Database Design

PostgreSQL 16 in production, SQLite for local development and tests. The schema is
managed by Alembic (`migrations/versions/`).

## ER diagram

```mermaid
erDiagram
    DEVICES ||--o{ TAGS : has
    TAGS ||--o{ MEASUREMENTS : records
    TAGS ||--o{ ALARMS : raises

    DEVICES {
        int id PK
        varchar name UK
        varchar host
        int port
        int unit_id
        bool enabled
        bool online
        timestamptz last_seen
        timestamptz created_at
    }
    TAGS {
        int id PK
        int device_id FK
        varchar name
        varchar register_type
        int address
        varchar data_type
        varchar word_order
        float scale
        float offset
        varchar unit
        float deadband
        float alarm_low
        float alarm_high
        float alarm_hysteresis
    }
    MEASUREMENTS {
        bigint id PK
        int tag_id FK
        timestamptz ts
        float value
        varchar quality
    }
    ALARMS {
        int id PK
        int tag_id FK
        varchar kind
        float value
        float limit
        bool active
        bool acknowledged
        timestamptz raised_at
        timestamptz cleared_at
    }
```

## Tables

| Table | Notes |
|---|---|
| `devices` | One row per Modbus endpoint. `name` is unique and used in MQTT topics. |
| `tags` | Register map. Unique `(device_id, name)`. Deleting a device cascades to its tags. |
| `measurements` | Time series. Only values outside the tag deadband are stored. |
| `alarms` | One row per alarm occurrence; `active=false` once cleared. |

## Indexes

| Index | Query it serves |
|---|---|
| `ix_measurements_tag_ts (tag_id, ts)` | History and aggregate queries for a tag and time range |
| `ix_alarms_active (tag_id, active)` | Lookup of active alarms during every ingest |

## Sizing

With 2 000 tags at 1 s polling and a typical 10 % change rate after deadband filtering,
the gateway stores about 17 million rows per day (~1.2 GB/day in PostgreSQL).

Set `RETENTION_DAYS` to limit this. The worker then deletes older measurements once an hour,
in small transactions. The newest value of each tag stays, because an unchanged value is
stored only once. Alarms are never deleted. New installations keep 90 days (`.env.example`);
without the setting, everything is kept.

For longer retention, convert `measurements` to a TimescaleDB hypertable and add a
continuous aggregate for 1-minute averages (see [deployment.md](deployment.md#scaling)).

## Migrations

```bash
alembic upgrade head          # apply
alembic downgrade -1          # roll back one revision
alembic revision -m "msg"     # new migration (edit the generated file)
```

Migrations run automatically when the `api` container starts.

Migration 0003 makes measurement ids 64-bit. PostgreSQL rewrites the table for this and locks
it meanwhile. Readings wait in the worker's memory during that time, see
[ADR-0004](adr/0004-buffer-samples-in-memory.md). With a long history, try it on a copy first.
