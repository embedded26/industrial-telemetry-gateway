"""Acquisition worker: polls every enabled device on a fixed cycle.

Run with:  python -m telemetry_gateway.worker
"""

import asyncio
import logging
import signal
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from telemetry_gateway.config import Settings, get_settings
from telemetry_gateway.db.models import Device
from telemetry_gateway.db.session import session_factory
from telemetry_gateway.logging_config import configure_logging, log_extra
from telemetry_gateway.services.ingest import IngestService
from telemetry_gateway.services.poller import (
    PymodbusReader,
    RegisterReader,
    next_backoff,
    poll_device,
)
from telemetry_gateway.services.publisher import Publisher, build_publisher

log = logging.getLogger("telemetry_gateway.worker")


class Worker:
    def __init__(self, settings: Settings, publisher: Publisher, reader_factory=None) -> None:
        self.settings = settings
        self.publisher = publisher
        self.reader_factory = reader_factory or (
            lambda d: PymodbusReader(d.host, d.port, settings.modbus_timeout_s)
        )
        self._readers: dict[int, RegisterReader] = {}
        self._backoff: dict[int, float] = {}
        self._next_try: dict[int, float] = {}
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run_cycle(self) -> int:
        """Poll all devices once; returns number of samples ingested."""
        loop = asyncio.get_running_loop()
        total = 0
        with session_factory()() as db:
            devices = db.scalars(
                select(Device).where(Device.enabled.is_(True)).options(selectinload(Device.tags))
            ).all()
            ingest = IngestService(db, self.publisher, self.settings.mqtt_topic_prefix)
            for device in devices:
                if loop.time() < self._next_try.get(device.id, 0):
                    continue
                reader = self._readers.setdefault(device.id, self.reader_factory(device))
                try:
                    samples = await poll_device(device, reader)
                except (ConnectionError, OSError, TimeoutError) as exc:
                    delay = next_backoff(
                        self._backoff.get(device.id, 0),
                        self.settings.poll_interval_s,
                        self.settings.max_backoff_s,
                    )
                    self._backoff[device.id] = delay
                    self._next_try[device.id] = loop.time() + delay
                    if device.online:
                        device.online = False
                        db.commit()
                    log.warning(
                        "device offline",
                        extra=log_extra(device=device.name, error=str(exc), retry_in_s=delay),
                    )
                    continue
                self._backoff.pop(device.id, None)
                device.online = True
                device.last_seen = datetime.now(UTC)
                for tag, value, ts in samples:
                    ingest.ingest(tag, value, ts)
                    total += 1
                db.commit()
        return total

    async def run(self) -> None:
        log.info("worker started", extra=log_extra(interval_s=self.settings.poll_interval_s))
        while not self._stop.is_set():
            started = asyncio.get_running_loop().time()
            try:
                await self.run_cycle()
            except Exception:
                log.exception("poll cycle failed")
            elapsed = asyncio.get_running_loop().time() - started
            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=max(0.0, self.settings.poll_interval_s - elapsed)
                )
            except TimeoutError:
                pass
        for reader in self._readers.values():
            reader.close()
        self.publisher.close()
        log.info("worker stopped")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    worker = Worker(settings, build_publisher(settings))
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)
    loop.run_until_complete(worker.run())


if __name__ == "__main__":
    main()
