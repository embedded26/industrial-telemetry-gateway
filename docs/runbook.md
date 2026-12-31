# Operations Runbook

## Health

```bash
./entry.sh ps        # container status
./entry.sh health    # /health/live and /health/ready
./entry.sh logs api  # or worker, db, mqtt
```

| Signal | Healthy value |
|---|---|
| `/health/ready` | 200 `{"database":"up"}` |
| Worker container | `healthy`: it finished a poll cycle within about a minute |
| Worker log | no repeated `device offline` for production devices |
| `GET /api/v1/devices` | `online: true`, `last_seen` within a few poll intervals |

Logs are JSON, one object per line, so they can be filtered with `jq`:

```bash
docker compose logs worker --no-log-prefix | jq 'select(.level=="WARNING")'
```

## Metrics

`/metrics` counts requests by route and status, and measures how long they take. A crash counts as
status 500. It needs the API key, so tell Prometheus to send it:

```yaml
scrape_configs:
  - job_name: telemetry-gateway
    http_headers:
      X-API-Key: { files: [/etc/prometheus/telemetry-gateway.key] }
    static_configs:
      - targets: ["telemetry-gateway:8000"]
```

Two alerts to start with:

```yaml
- alert: ServerErrors
  expr: sum(rate(http_requests_total{job="telemetry-gateway",status=~"5.."}[5m])) > 0
  for: 5m
- alert: ServiceDown
  expr: up{job="telemetry-gateway"} == 0
  for: 2m
```

The figures describe one API process and start at zero when it restarts.

## Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| Device stays `online: false` | Wrong IP/port, firewall, PLC connection limit reached | `nc -vz <host> 502` from the host; check PLC max connections; verify `unit_id` |
| Every device is `online: false`, `last_seen` stands still | The worker does not run or cannot write | `docker compose ps worker`; `./entry.sh logs worker` |
| Values look wrong by a factor of 10/100 | Scale mismatch | Compare with the vendor register map; update tag `scale` |
| 32-bit values are huge or nonsense | Word order | Switch tag `word_order` between `big` and `little` |
| Negative values show as 65 5xx | Signedness | Use `int16`/`int32` instead of unsigned |
| No history stored but device online | Deadband too large | Lower tag `deadband` |
| Alarms flicker | Hysteresis too small | Increase `alarm_hysteresis` |
| `/health/ready` returns 503 | Database down or credentials wrong | `./entry.sh logs db`; check `.env` |
| Worker logs `database unavailable, buffering samples` | Database down or restarting | Start the database and leave the worker running: the samples are in its memory |
| Worker logs `mqtt messages are being dropped` | Broker away for longer than 10,000 messages | Restore the broker; history is complete in the database |
| MQTT consumers get nothing | Broker down or wrong prefix | `./entry.sh logs mqtt`; `./entry.sh mqtt-sub` |
| 401 on every call | Wrong key | Use `API_KEY` from `.env` in `X-API-Key` header |

## Common procedures

**Add a device:** `POST /api/v1/devices`, then `POST /api/v1/devices/{id}/tags` for each
register. The worker picks it up on the next cycle; no restart needed.

**Temporarily stop polling a device:** `PATCH /api/v1/devices/{id}` with `{"enabled": false}`.

**Rotate the API key:** update `API_KEY` in `.env`, run `./entry.sh restart`, update clients.

**Free disk space:** lower `RETENTION_DAYS` and restart the worker. It deletes older
measurements after its first cycle. Then run `VACUUM (ANALYZE) measurements;`.

**Full reset (demo only):** `./entry.sh clean` removes containers *and* volumes.
