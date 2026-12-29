# ADR-0004: Buffer samples in memory during a database outage

- Status: Accepted
- Date: 2026-12-29

## Context
Restarting or upgrading PostgreSQL lost every reading taken meanwhile, because the worker
stored each poll once and could not even load its device list.

## Decision
The worker keeps polling the last known devices. Polls wait in memory, per device and in
order, and are stored with their original time once the database answers. The buffer holds
`BUFFER_MAX_SAMPLES` samples (about 60 MB at the default of 500,000) and drops the oldest first.

## Alternatives considered
- Buffer file on disk: also survives a worker crash, but needs its own format, recovery and
  disk limits. The database is normally on the same host, so a power cut stops both.
- Publish to MQTT first and store from there: makes the broker a second single point of failure.

## Consequences
- 300 tags at 2 s polling are covered for about 55 minutes.
- Samples are lost if the worker itself stops while the database is down. It logs how many.
- MQTT values and alarms are delayed too, because they are published only once stored.
- If the connection breaks exactly while a commit is confirmed, one poll can be stored twice.
