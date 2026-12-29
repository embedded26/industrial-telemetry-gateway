# Docker and Environment Setup

## Prerequisites

Docker Engine 24+ with the Compose plugin, Bash, Python 3.11+ (only for local development).

## Quick start

```bash
./entry.sh up        # creates .env with random secrets, builds and starts the stack
./entry.sh seed      # registers the simulator PLC and its 5 tags
./entry.sh logs worker
```

Open http://localhost:8000/docs and use the `API_KEY` from `.env`.

## Image

The `Dockerfile` is multi-stage:

1. **builder** - installs dependencies into `/opt/venv`.
2. **runtime** - copies only the virtualenv and source, runs as non-root user `app`,
   exposes port 8000 and defines a `HEALTHCHECK` against `/health/live`.

`docker/entrypoint.sh` runs `alembic upgrade head` before starting Uvicorn, or runs any
other command (used by the worker and simulator services).

## Compose services

| Service | Image | Ports | Health check |
|---|---|---|---|
| db | postgres:16-alpine | – | `pg_isready` |
| mqtt | eclipse-mosquitto:2 | 1883 | – |
| api | local build | 8000 | `/health/live` |
| worker | local build | – | (starts after api is healthy) |
| simulator | local build | 5020 | TCP connect |

For production remove the `simulator` service and point devices at real PLCs.

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | development | Free-form environment name |
| `LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR |
| `API_PORT` | 8000 | Host port for the API |
| `API_KEY` | – | Required header value for `/api/v1/*` (min 8 chars) |
| `POSTGRES_USER/PASSWORD/DB` | – | Database credentials |
| `DATABASE_URL` | built in compose | SQLAlchemy URL |
| `MQTT_ENABLED` | true | Disable to run without a broker |
| `MQTT_HOST` / `MQTT_PORT` | mqtt / 1883 | Broker address |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | telemetry_gateway / generated | Broker credentials, required by Docker Compose |
| `MQTT_TOPIC_PREFIX` | plant/telemetry | Topic root |
| `MQTT_CLIENT_ID` | telemetry-gateway | Must be unique per broker |
| `MQTT_TLS` | false | Encrypt the connection and verify the broker's certificate |
| `MQTT_CA_FILE` | system CAs | CA certificate, for a broker with a private CA |
| `MQTT_CERT_FILE` / `MQTT_KEY_FILE` | none | Client certificate, if the broker asks for one |
| `POLL_INTERVAL_S` | 2.0 | Poll cycle |
| `BUFFER_MAX_SAMPLES` | 500000 | Samples kept in memory while the database is down |
| `RETENTION_DAYS` | 0 (90 in `.env.example`) | Delete older measurements; 0 keeps everything |
| `MODBUS_TIMEOUT_S` | 2.0 | Per-request timeout |
| `MAX_BACKOFF_S` | 30 | Upper bound for offline retry delay |
| `SIM_PORT` | 5020 | Simulator port |

`./entry.sh setup` (or `up`) copies `.env.example` to `.env` and replaces placeholder
secrets with random values. `.env` is git-ignored.
