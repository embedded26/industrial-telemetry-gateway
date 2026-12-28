# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
