# ADR-0001: Separate API and acquisition worker processes

- Status: Accepted
- Date: 2026-12-01

## Context
Polling must run on a steady cycle. Running it inside the web server would couple
acquisition timing to HTTP load and make restarts of either part disruptive.

## Decision
Run two processes from the same image: `api` (FastAPI/Uvicorn) and `worker`
(asyncio loop). They share only the database.

## Consequences
- Positive: independent restarts and scaling; API traffic cannot delay polling.
- Positive: workers can later be sharded per site or device group.
- Negative: configuration changes reach the worker on the next cycle, not instantly
  (acceptable; cycle is seconds).
