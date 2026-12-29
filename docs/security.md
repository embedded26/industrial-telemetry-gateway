# Security Considerations

The gateway bridges an operational technology (OT) network and an IT network, so it is
designed with IEC 62443 zone/conduit thinking: it is the single conduit between zones.

## Threat model (STRIDE summary)

| Threat | Example | Mitigation |
|---|---|---|
| Spoofing | Unauthenticated client changes tag config | API key on all `/api/v1` routes, constant-time compare |
| Tampering | Modified values on MQTT | Broker auth + TLS; consumers subscribe read-only |
| Repudiation | Unknown who changed config | Request log with request id, method, path, status |
| Information disclosure | Stack traces leak internals | Generic 500 body; details only in server logs |
| Denial of service | Large history queries | `limit` capped at 10 000 rows; indexes on (tag_id, ts) |
| Elevation of privilege | Writes to PLCs | Gateway is read-only: no Modbus write function codes are used |

## Built-in controls

- Secrets only via environment; `.env` is git-ignored and generated with random values.
- The MQTT broker requires a login and is published on localhost only.
- Container runs as a non-root user; minimal `python:slim` base; multi-stage build.
- Input validation on every request body (types, ranges, name patterns).
- SQL access only through SQLAlchemy (parameterised queries).
- Dependabot updates for pip packages, actions and base images.

## Hardening checklist for production

- [ ] Generate a long `API_KEY` (`openssl rand -hex 32`) and rotate it periodically.
- [ ] Terminate TLS at a reverse proxy; do not expose port 8000 directly.
- [ ] Mosquitto: TLS listener on 8883, a separate login per consumer, and ACLs that make
      consumers read-only. Anonymous access is already off.
- [ ] Place the gateway in a DMZ with separate OT/IT interfaces and no routing between them.
- [ ] Restrict PostgreSQL to the compose network (no published port).
- [ ] Enable log shipping and alert on repeated 401 responses.
- [ ] Back up the database and test restores.

## MQTT over TLS

Add a TLS listener to `docker/mosquitto/mosquitto.conf` and mount the certificates:

```
listener 8883
cafile /mosquitto/certs/ca.pem
certfile /mosquitto/certs/server.pem
keyfile /mosquitto/certs/server.key
```

Then set `MQTT_TLS=true`, `MQTT_PORT=8883` and, for a private CA, `MQTT_CA_FILE`. The gateway
always verifies the certificate, including the host name, so the certificate must name the
host in `MQTT_HOST`. There is no setting to skip this check.

## Modbus note

Modbus TCP has no authentication or encryption. Never expose PLCs to the IT network;
keep the gateway as the only client and limit OT access with firewall rules.
