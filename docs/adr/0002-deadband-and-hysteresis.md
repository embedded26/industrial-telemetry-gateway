# ADR-0002: Report-by-exception with deadband and alarm hysteresis

- Status: Accepted
- Date: 2026-12-01

## Context
Most process values change slowly. Storing every poll wastes storage and network.
Values hovering around a limit would raise and clear alarms repeatedly ("chattering").

## Decision
Store and publish a value only when it differs from the last stored value by at least
the tag `deadband`. Alarms clear only after the value returns past the limit by
`alarm_hysteresis`, following common ISA-18.2 practice.

## Consequences
- Large reduction in rows and messages for slow signals.
- Deadband 0 keeps every sample when full resolution is needed.
- Consumers must treat the last value as valid until a new one arrives.
