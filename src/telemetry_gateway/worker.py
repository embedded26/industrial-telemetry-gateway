"""Acquisition worker: polls every enabled device on a fixed cycle.

Run with:  python -m telemetry_gateway.worker
Health check:  python -m telemetry_gateway.worker --check
"""

import asyncio
import logging
import signal
import sys
import time
from collections import defaultdict, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select, update
from sqlalchemy.exc import InterfaceError, InternalError, OperationalError
from sqlalchemy.orm import selectinload

from telemetry_gateway.config import Settings, get_settings
from telemetry_gateway.db.models import Device, Tag
from telemetry_gateway.db.session import session_factory
from telemetry_gateway.logging_config import configure_logging, log_extra
from telemetry_gateway.services.ingest import IngestService
from telemetry_gateway.services.poller import (
    PymodbusReader,
    RegisterReader,
    Sample,
    next_backoff,
    poll_device,
)
from telemetry_gateway.services.publisher import Publisher, build_publisher
from telemetry_gateway.services.retention import purge_measurements

log = logging.getLogger("telemetry_gateway.worker")

# InternalError: the server refuses to write, for example after a switch to its standby.
DATABASE_DOWN = (OperationalError, InterfaceError, InternalError)
PURGE_INTERVAL_S = 3600.0
HEARTBEAT_LIMIT_S = 60.0
POLL_LIMIT_S = 300.0  # far above the slowest real device, so that no poll hangs forever
SHUTDOWN_SAVE_S = 5.0


@dataclass
class DeviceState:
    """What the worker remembers about a device between cycles."""

    device: Device  # as of the latest cycle
    reader: RegisterReader
    backoff: float = 0.0
    next_try: float = 0.0
    tag_errors: dict[str, str] = field(default_factory=dict)
    unsaved: deque[list[Sample]] = field(default_factory=deque)  # polls not yet in the database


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
        self._polls: dict[int, asyncio.Task[int]] = {}  # by device id; may outlast a cycle
        self._endpoints: defaultdict[tuple[str, int], asyncio.Lock] = defaultdict(asyncio.Lock)
        self._devices: Sequence[Device] = []
        self._database_up = True
        self._save_until = 0.0
        self._next_purge = 0.0
        self._purge_task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def stop(self) -> None:
        self._stop.set()

    async def run_cycle(self, patience_s: float | None = None) -> int:
        """Poll all devices once; returns number of samples ingested.

        Waits at most `patience_s` for the answers. A poll that takes longer goes on, and its
        device is left out of the next cycles until it ends, so the other devices keep their pace.

        Devices are polled concurrently and each is stored in its own transaction, so a failure
        stays with the device that caused it. Devices that share a host and port, such as units
        behind one serial gateway, take turns because the gateway serves one request at a time.

        While the database is down, the last known devices are polled and samples wait in memory.
        """
        try:
            self._devices = self._load_devices()
            self._set_database_up(True)
        except DATABASE_DOWN as exc:
            self._set_database_up(False, str(exc))
        devices = self._devices
        self._sync_states(devices)
        # A long outage leaves more than one cycle can store, so catch up over several.
        self._save_until = time.monotonic() + self.settings.poll_interval_s
        stored = sum(self._save(device) for device in devices)  # left over from an outage
        now = asyncio.get_running_loop().time()
        for device in devices:
            state = self._states[device.id]
            if device.id not in self._polls and now >= state.next_try:
                self._polls[device.id] = asyncio.create_task(self._process(state))
        if self._polls:
            await asyncio.wait(self._polls.values(), timeout=patience_s)
        for device_id, poll in list(self._polls.items()):
            if poll.done():
                del self._polls[device_id]
                stored += poll.result()
        self._limit_buffer()
        return stored

    def _load_devices(self) -> Sequence[Device]:
        with session_factory()() as db:
            return db.scalars(
                select(Device)
                .where(Device.enabled.is_(True))
                # Tag.device too, because these objects are used after this session closes.
                .options(selectinload(Device.tags).joinedload(Tag.device))
            ).all()

    def _set_database_up(self, up: bool, error: str = "") -> None:
        if up and not self._database_up:
            log.info("database available again", extra=log_extra(buffered=self.buffered))
        elif not up and self._database_up:
            log.error("database unavailable, buffering samples", extra=log_extra(error=error))
        self._database_up = up

    @property
    def buffered(self) -> int:
        return sum(len(batch) for state in self._states.values() for batch in state.unsaved)

    def _limit_buffer(self) -> None:
        """Drop the oldest polls once more samples wait than the settings allow."""
        excess = dropped = self.buffered - self.settings.buffer_max_samples
        while excess > 0:
            waiting = [state.unsaved for state in self._states.values() if state.unsaved]
            excess -= len(min(waiting, key=lambda unsaved: unsaved[0][0][2]).popleft())
        if dropped > 0:
            log.error(
                "buffer full, oldest samples dropped", extra=log_extra(dropped=dropped - excess)
            )

    def _sync_states(self, devices: Sequence[Device]) -> None:
        """Keep one reader per device; replace it when the address changes."""

        def address(device: Device) -> tuple[str, int, int]:
            return device.host, device.port, device.unit_id

        current = {device.id: device for device in devices}
        unsaved = {}
        for device_id, state in list(self._states.items()):
            device = current.get(device_id)
            if device is None or address(device) != address(state.device):
                if poll := self._polls.pop(device_id, None):
                    poll.cancel()  # its answer would come from the old address
                state.reader.close()
                unsaved[device_id] = self._states.pop(device_id).unsaved
        for device in devices:
            if device.id in self._states:
                self._states[device.id].device = device
            else:
                self._states[device.id] = DeviceState(
                    device,
                    self.reader_factory(device),
                    unsaved=unsaved.get(device.id, deque()),
                )

    async def _process(self, state: DeviceState) -> int:
        """Poll and store one device. Never raises, so other devices are not affected."""
        device = state.device
        try:
            async with self._endpoints[(device.host, device.port)]:
                async with asyncio.timeout(POLL_LIMIT_S):
                    result = await poll_device(device, state.reader)
        except (ConnectionError, OSError, TimeoutError) as exc:
            self._back_off(device, state, str(exc) or "poll took too long")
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
        if result.samples:
            state.unsaved.append(result.samples)
        # Its tags may have changed during a long poll, so use the device as it is now.
        return self._save(state.device, seen=datetime.now(UTC))

    def _save(self, device: Device, seen: datetime | None = None) -> int:
        """Store the device's waiting polls, oldest first; returns the number of samples.

        Stores at least one poll, and more until the time set for this cycle is up.
        """
        unsaved = self._states[device.id].unsaved
        known = {tag.id for tag in device.tags}
        saved = 0
        if not self._database_up or not (unsaved or seen):
            return 0
        try:
            with session_factory()() as db:
                if seen:
                    db.execute(
                        update(Device)
                        # It may have been switched off while it was polled.
                        .where(Device.id == device.id, Device.enabled.is_(True))
                        .values(online=True, last_seen=seen)
                    )
                    db.commit()
                ingest = IngestService(db, self.publisher, self.settings.mqtt_topic_prefix)
                while unsaved:
                    # A tag may have been deleted while its samples were waiting.
                    samples = [sample for sample in unsaved[0] if sample[0].id in known]
                    ingest.ingest_batch(samples)
                    unsaved.popleft()
                    saved += len(samples)
                    if time.monotonic() > self._save_until:
                        break
        except DATABASE_DOWN as exc:
            self._set_database_up(False, str(exc))
        except Exception:  # not caused by an outage, so trying the same samples again is no use
            log.exception("could not store samples", extra=log_extra(device=device.name))
            if unsaved:
                unsaved.popleft()
        return saved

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
        if not self._database_up:
            return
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

    def _start_purge(self) -> None:
        """Delete expired measurements once an hour, in a thread so that polling continues."""
        now = asyncio.get_running_loop().time()
        if not self.settings.retention_days or not self._database_up or now < self._next_purge:
            return
        self._next_purge = now + PURGE_INTERVAL_S
        self._purge_task = asyncio.create_task(asyncio.to_thread(self._purge))

    def _purge(self) -> None:
        before = datetime.now(UTC) - timedelta(days=self.settings.retention_days)
        try:
            with session_factory()() as db:
                deleted = purge_measurements(db, before)
        except Exception:
            log.exception("could not delete expired measurements")
        else:
            log.info("expired measurements deleted", extra=log_extra(count=deleted))

    async def run(self) -> None:
        log.info("worker started", extra=log_extra(interval_s=self.settings.poll_interval_s))
        while not self._stop.is_set():
            started = asyncio.get_running_loop().time()
            try:
                await self.run_cycle(self.settings.poll_interval_s)
                Path(self.settings.worker_heartbeat_file).touch()  # noqa: ASYNC240
                self._start_purge()
            except Exception:
                log.exception("poll cycle failed")
            elapsed = asyncio.get_running_loop().time() - started
            try:
                await asyncio.wait_for(
                    self._stop.wait(), timeout=max(0.0, self.settings.poll_interval_s - elapsed)
                )
            except TimeoutError:
                pass
        for poll in self._polls.values():
            poll.cancel()
        await asyncio.gather(*self._polls.values(), return_exceptions=True)
        if self._purge_task:
            await self._purge_task
        self._database_up = True  # one last try for samples that are still waiting
        self._save_until = time.monotonic() + SHUTDOWN_SAVE_S
        for device in self._devices:
            self._save(device)
        if self.buffered:
            log.error("samples lost at shutdown", extra=log_extra(count=self.buffered))
        for state in self._states.values():
            state.reader.close()
        self.publisher.close()
        log.info("worker stopped")


def heartbeat_is_fresh(settings: Settings) -> bool:
    """Whether a worker on this machine finished a poll cycle recently."""
    try:
        age = time.time() - Path(settings.worker_heartbeat_file).stat().st_mtime
    except FileNotFoundError:
        return False
    return age < HEARTBEAT_LIMIT_S + 3 * settings.poll_interval_s


def main() -> None:
    settings = get_settings()
    if "--check" in sys.argv[1:]:
        sys.exit(0 if heartbeat_is_fresh(settings) else 1)
    configure_logging(settings.log_level)
    worker = Worker(settings, build_publisher(settings))
    loop = asyncio.new_event_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, worker.stop)
    loop.run_until_complete(worker.run())


if __name__ == "__main__":
    main()
