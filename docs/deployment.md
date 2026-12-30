# Deployment and Infrastructure

## Deployment view

```mermaid
flowchart LR
    subgraph OT["OT VLAN 10.10.0.0/24"]
        PLC[PLCs / meters]
    end
    subgraph DMZ["Edge PC (dual NIC)"]
        direction TB
        worker
        api
        db[(PostgreSQL volume)]
        mqtt
    end
    subgraph IT["IT VLAN"]
        clients[Dashboards / MES]
    end
    PLC -- "502/tcp (NIC 1)" --> worker
    api -- "8000/tcp via reverse proxy (NIC 2)" --> clients
    mqtt -- "8883/tcp TLS (NIC 2)" --> clients
```

Recommended: the gateway host has one interface on the OT network and one on the IT
network, with no IP forwarding between them. Only the gateway talks to PLCs.

## Production checklist

1. Copy the repository (or pull the image from GHCR) to the edge host.
2. `./entry.sh setup`, then edit `.env`: strong `API_KEY`, database password, `APP_ENV=production`.
3. Remove the `simulator` service from `docker-compose.yml` (or use an override file).
4. Put the API behind a reverse proxy with TLS (nginx, Traefik or Caddy).
5. Configure Mosquitto with TLS on 8883 (see [security.md](security.md)).
6. `./entry.sh up`, then `./entry.sh health`.
7. Register devices and tags through the API (or adapt `scripts/seed_demo.py`).
8. Set `RETENTION_DAYS` and schedule database backups.

## Images and releases

- CI builds the image on every push and validates the compose file.
- The `Release` workflow, started with a version, publishes `ghcr.io/<owner>/industrial-telemetry-gateway:vX.Y.Z`.

## Backups

```bash
./entry.sh backup                # writes the database to backups/<time>.dump
./entry.sh restore <file>        # stops the services, loads the file, starts them again
```

Run `backup` from cron and copy the files to another machine, together with `.env`: it holds the
passwords, and the backup does not. `restore` keeps the data it replaces in a second database and says
how to delete it. If the backup cannot be loaded, the current database stays as it is, and `./entry.sh up` starts the services
again. CI runs both commands on every change.

## Upgrades

```bash
git pull            # or update the image tag
./entry.sh build
./entry.sh up       # api runs migrations on start
./entry.sh health
```

Roll back by redeploying the previous tag and running `alembic downgrade <revision>` if
the release contained a migration.

## Scaling

| Load | Approach |
|---|---|
| > 50 devices or slow devices | Run several workers, each with a device filter (extend `Worker` query by name prefix or site) |
| Many API readers | Scale `api` replicas behind the proxy |
| Long history | TimescaleDB image + `SELECT create_hypertable('measurements','ts', migrate_data => true);` |
| Many MQTT subscribers | Broker cluster or bridge to a central broker |

## Resource guidance

| Size | Devices / tags | CPU / RAM | Disk (90 days) |
|---|---|---|---|
| Small | 10 / 300 | 1 vCPU / 1 GB | 20 GB |
| Medium | 50 / 2 000 | 2 vCPU / 2 GB | 120 GB |
