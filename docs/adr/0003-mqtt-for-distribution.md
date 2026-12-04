# ADR-0003: MQTT for live data, REST for configuration and history

- Status: Accepted
- Date: 2026-12-01

## Context
Several consumers need live values; others need history or configuration access.
Polling a REST API for live data scales poorly.

## Decision
Publish live values and alarm transitions to MQTT (QoS 1, topic per tag). Use the REST
API for configuration, history and alarm acknowledgement.

## Alternatives considered
- OPC UA server: richer model, heavier stack and client requirements.
- Kafka: excellent for large pipelines, too heavy for a single edge PC.

## Consequences
- Any MQTT client can subscribe with wildcards (`plant/telemetry/#`).
- Broker availability does not affect storage (publisher degrades gracefully).
