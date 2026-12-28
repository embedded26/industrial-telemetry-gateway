# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]
### Security
- The service no longer starts with a missing or placeholder `API_KEY`.
- The MQTT broker requires `MQTT_USERNAME` and `MQTT_PASSWORD`, and is published on localhost only.
  Add both to an existing `.env` before upgrading.

## [1.0.0] - 2026-12-01
### Added
- Initial public release.
