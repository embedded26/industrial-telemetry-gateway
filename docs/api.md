# API Reference

Interactive OpenAPI docs are served at `/docs` (Swagger UI) and `/redoc`.

## Authentication

All `/api/v1/*` endpoints require the header `X-API-Key: <API_KEY>`.
Health endpoints are public. A missing or wrong key returns `401`.

## Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/health/live` | Process is running |
| GET | `/health/ready` | Database reachable (503 otherwise) |
| GET | `/metrics` | Request counts, durations and process figures in the Prometheus format; needs the API key |
| GET | `/api/v1/devices` | List devices |
| POST | `/api/v1/devices` | Create device |
| GET | `/api/v1/devices/{id}` | Get device |
| PATCH | `/api/v1/devices/{id}` | Update host, port, unit id or enabled |
| DELETE | `/api/v1/devices/{id}` | Delete device and its tags |
| GET | `/api/v1/devices/{id}/tags` | List tags of a device |
| POST | `/api/v1/devices/{id}/tags` | Create tag |
| GET | `/api/v1/tags/{id}` | Get tag |
| PUT | `/api/v1/tags/{id}` | Replace tag definition |
| DELETE | `/api/v1/tags/{id}` | Delete tag |
| GET | `/api/v1/tags/{id}/measurements?start&end&limit` | Raw history, newest first |
| GET | `/api/v1/tags/{id}/aggregate?start&end` | count, min, max, avg, first/last timestamp |
| POST | `/api/v1/tags/{id}/samples` | Inject a sample (goes through deadband and alarms). `ts` may be at most 5 minutes ahead. A sample older than the newest value or alarm of the tag is stored without touching the alarms |
| GET | `/api/v1/alarms?active=true` | List alarms |
| POST | `/api/v1/alarms/{id}/ack` | Acknowledge alarm |

## Examples

Create a device:

```bash
curl -X POST http://localhost:8000/api/v1/devices \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"name":"plc-line-1","host":"192.168.10.20","port":502,"unit_id":1}'
```

```json
{"id":1,"name":"plc-line-1","host":"192.168.10.20","port":502,"unit_id":1,
 "enabled":true,"online":false,"last_seen":null}
```

Create a tag (float32 pressure at registers 4-5 with alarms):

```bash
curl -X POST http://localhost:8000/api/v1/devices/1/tags \
  -H "X-API-Key: $API_KEY" -H "Content-Type: application/json" \
  -d '{"name":"line_pressure","address":4,"data_type":"float32","unit":"bar",
       "deadband":0.02,"alarm_low":3.5,"alarm_high":5.0,"alarm_hysteresis":0.1}'
```

Aggregate for the last hour:

```bash
curl -G http://localhost:8000/api/v1/tags/4/aggregate -H "X-API-Key: $API_KEY" \
  --data-urlencode "start=$(date -u -d '-1 hour' +%FT%TZ)"
```

## Validation rules

| Field | Rule |
|---|---|
| device `name`, tag `name` | 1-64 chars, `[a-zA-Z0-9_.-]` |
| `port` | 1-65535 |
| `unit_id` | 0-247 |
| `address` | 0-65535 |
| `data_type` | uint16, int16, uint32, int32, float32 |
| `deadband`, `alarm_hysteresis` | ≥ 0 |
| `alarm_low` / `alarm_high` | low must be lower than high |

## Errors

| Status | Meaning |
|---|---|
| 401 | Missing or invalid API key |
| 404 | Resource not found |
| 409 | Duplicate device name or tag name on device |
| 422 | Validation error (body lists failing fields) |
| 500 | Unexpected error (details only in server logs) |
| 503 | `/health/ready` when the database is unreachable |

## MQTT topics

| Topic | Payload |
|---|---|
| `<prefix>/<device>/<tag>` | `{"ts":"...","value":4.31,"unit":"bar","quality":"good"}` |
| `<prefix>/<device>/<tag>/alarm` | `{"state":"raised","kind":"high","value":5.2,"limit":5.0}` |

`<prefix>` defaults to `plant/telemetry`. Messages use QoS 1.
