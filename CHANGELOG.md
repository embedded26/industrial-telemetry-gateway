# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- Slow or dead devices no longer hold up the others. With eight dead units behind one address, a
  healthy device that was due every 0.2 s got a value every 3 s.
- `online` turns false about five minutes after a device was last seen. It stayed true after the
  worker had stopped.
- An old manual sample no longer raises or clears the alarms of today. It is stored in the history.
- A poll that never ends is given up after five minutes.
- A new `unit_id` takes effect at once, without the backoff of the old one.
- `entry.sh` and the container start in a clone on Windows. Git changed the line endings of the scripts.

### Security
- The [OpenSSF Scorecard](https://scorecard.dev) rates the protection of this repository every week, and the README shows the result.
- The base image is pinned by its digest, so a build always starts from the same image. Dependabot updates it.

## [3.0.0] - 2026-12-30

### Added
- CI runs the whole stack against the simulated PLC, through an outage of the database and of the
  PLC.
- `/metrics` in the Prometheus format, with the API key. Requests that crash are now logged and counted.
- CI scans the image for known vulnerabilities, checks the code for security mistakes and fails if test
  coverage drops. A release needs matching versions and a changelog section, and its image has a
  parts list (SBOM) and a build record.
- `./entry.sh backup` and `restore`, tested in CI. The command in the documentation could write a
  damaged file when it was run in a terminal.
- Samples wait in the worker's memory while the database is down, and are stored with their
  original time afterwards (`BUFFER_MAX_SAMPLES`).
- `RETENTION_DAYS` deletes old measurements. Without it, everything is kept as before.
- MQTT over TLS, with optional client certificates, and `MQTT_CLIENT_ID`.
- A health check for the worker container.
- A release workflow that builds and signs everything for a version and leaves a draft, which a person reads and publishes. It can be rehearsed.
- CodeQL and a check of new dependencies on every pull request.
- Issue forms, and release notes in `docs/releases/`.

### Changed
- Containers of this project run without extra Linux rights, and their logs are limited to 50 MB each.
- `X-Request-ID` is kept only if it has at most 64 letters, digits, dots, dashes or underscores.
- The image and CI use Python 3.15.
- Measurement ids are 64-bit. Migration 0003 rewrites the table and locks it meanwhile.
- Wrong MQTT certificate settings stop the worker at start-up instead of turning MQTT off.
- A manual sample more than 5 minutes in the future is refused. It would hide the real values.

### Fixed
- `./entry.sh setup` repeats an installation that was interrupted, and installs new package versions after an update.
- The worker no longer collects every message in memory when MQTT is disabled.
- The queue of messages for an unreachable broker is limited to 10,000.
- Another `API_PORT` in `.env` moved the port inside the container too, so nothing answered.
- Input that the service cannot use gets a clear 401, 413 or 422 instead of a 500: ids above 32 bits,
  text with NUL characters, NaN and infinity, API keys that are not ASCII.
- The size of a request body is limited before the key is checked.
- A database host that vanished is noticed after 15 seconds, also on an open connection.
- Null for a device field, and a tag name that is already in use, gave a 500 on update.
- An alarm stayed active for ever when its limit was removed.
- Values below 0.0000005, such as a pressure in a vacuum chamber, were stored as 0.
- A device that is switched off no longer shows as online.
- Samples are kept in memory when the database is read-only, for example after a switch to a standby.

## [0.1.0] - 2026-12-28
First tagged release.

### Changed
- Dependencies are locked with hashes, and the image is built on Python 3.13.
- CI also runs the tests and migrations on PostgreSQL, checks types and audits dependencies.
- Workflow actions are pinned to commits, and dependency updates arrive grouped.

### Fixed
- Devices are polled concurrently, and a device or value that fails no longer affects the others.
- NaN and infinite values are dropped by the worker and refused by the API with a 422.
- Creation timestamps are NOT NULL in the database, as the models already declared.
- The simulator starts again: it had crashed on launch with pymodbus 3.17.

### Removed
- The Dependabot auto-merge workflow, which never started and held write access.

### Security
- The service no longer starts with a missing or placeholder `API_KEY`.
- The MQTT broker requires `MQTT_USERNAME` and `MQTT_PASSWORD`, and is published on localhost only.
  Add both to an existing `.env` before upgrading.
