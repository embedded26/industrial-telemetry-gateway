"""Acquisition worker: polls every enabled device on a fixed cycle.

Run with:  python -m telemetry_gateway.worker
"""

import asyncio
import logging
import signal
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.orm import selectinload

from telemetry_gateway.config import Settings, get_settings
from telemetry_gateway.db.models import Device, Tag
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


@dataclass
class DeviceState:
    """What the worker remembers about a device between cycles."""

    host: str
    port: int
    reader: RegisterReader
    backoff: float = 0.0
    next_try: float = 0.0
    tag_errors: dict[str, str] = field(default_factory=dict)


class Worker:
    def __init__(
        self,
        settings: Settings,
        publisher: Publisher,
        reader_factory: Callable[[Device], RegisterReader] | None = None,
    ) -> None:
        self.settings = settings
        self.publisher = publisher
        self.reader_factory = reader_factory or (
            lambda d: PymodbusReader(d.host, d.port, settings.modbus_timeout_s)
        )
        self._states: dict[int, DeviceState] = {}
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run_cycle(self) -> int:
        """Poll all devices once; returns number of samples ingested.

        Devices are polled concurrently and each is stored in its own transaction, so a failure
        stays with the device that caused it. Devices that share a host and port, such as units
        behind one serial gateway, take turns because the gateway serves one request at a time.
        """
        with session_factory()() as db:
            devices = db.scalars(
                select(Device)
                .where(Device.enabled.is_(True))
                # Tag.device too, because these objects are used after this session closes.
                .options(selectinload(Device.tags).joinedload(Tag.device))
            ).all()
        self._sync_states(devices)
        now = asyncio.get_running_loop().time()
        locks: defaultdict[tuple[str, int], asyncio.Lock] = defaultdict(asyncio.Lock)
        counts = await asyncio.gather(
            *(
                self._process(device, locks[(device.host, device.port)])
                for device in devices
                if now >= self._states[device.id].next_try
            )
        )
        return sum(counts)

    def _sync_states(self, devices: Sequence[Device]) -> None:
        """Keep one reader per device; replace it when the address changes."""
        current = {device.id: device for device in devices}
        for device_id, state in list(self._states.items()):
            device = current.get(device_id)
            if device is None or (device.host, device.port) != (state.host, state.port):
                state.reader.close()
                del self._states[device_id]
        for device in devices:
            if device.id not in self._states:
                self._states[device.id] = DeviceState(
                    device.host, device.port, self.reader_factory(device)
                )

    async def _process(self, device: Device, endpoint_lock: asyncio.Lock) -> int:
        """Poll and store one device. Never raises, so other devices are not affected."""
        state = self._states[device.id]
        try:
            async with endpoint_lock:
                result = await poll_device(device, state.reader)
        except (ConnectionError, OSError, TimeoutError) as exc:
            self._back_off(device, state, str(exc))
            return 0
        except Exception as exc:
            log.exception("unexpected poll error", extra=log_extra(device=device.name))
            self._back_off(device, state, repr(exc))
            return 0
        state.backoff = state.next_try = 0.0
        if result.errors != state.tag_errors:  # log changes, not the same fault every cycle
            log.warning(
                "tag errors changed", extra=log_extra(device=device.name, errors=result.errors)
            )
            state.tag_errors = result.errors
        try:
            with session_factory()() as db:
                db.execute(
                    update(Device)
                    .where(Device.id == device.id)
                    .values(online=True, last_seen=datetime.now(UTC))
                )
                IngestService(db, self.publisher, self.settings.mqtt_topic_prefix).ingest_batch(
                    result.samples
                )
        except Exception:
            log.exception("could not store samples", extra=log_extra(device=device.name))
            return 0
        return len(result.samples)

    def _back_off(self, device: Device, state: DeviceState, error: str) -> None:
        state.reader.close()  # reconnect from a clean state on the next attempt
        state.backoff = next_backoff(
            state.backoff, self.settings.poll_interval_s, self.settings.max_backoff_s
        )
        state.next_try = asyncio.get_running_loop().time() + state.backoff
        log.warning(
            "device offline",
            extra=log_extra(device=device.name, error=error, retry_in_s=state.backoff),
        )
        try:
            with session_factory()() as db:
                db.execute(
                    update(Device)
                    .where(Device.id == device.id, Device.online.is_(True))
                    .values(online=False)
                )
                db.commit()
        except Exception:
            log.exception("could not mark device offline", extra=log_extra(device=device.name))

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
        for state in self._states.values():
            state.reader.close()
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
