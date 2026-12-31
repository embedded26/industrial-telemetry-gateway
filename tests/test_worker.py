import asyncio
import os
import time
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event, select, update
from sqlalchemy.exc import InternalError, OperationalError

from telemetry_gateway.config import get_settings
from telemetry_gateway.db.models import Device, Measurement, Tag
from telemetry_gateway.db.session import get_engine, session_factory
from telemetry_gateway.services.codec import encode
from telemetry_gateway.services.ingest import IngestService
from telemetry_gateway.services.publisher import NullPublisher
from telemetry_gateway.worker import Worker, heartbeat_is_fresh
from tests.test_poller import FakeReader


class RecordingPublisher(NullPublisher):
    def __init__(self):
        self.messages = []

    def publish(self, topic, payload):
        self.messages.append((topic, payload))


def seed(db):
    device = Device(name="plc", host="sim", port=5020, unit_id=1)
    device.tags = [
        Tag(
            name="level",
            address=0,
            data_type="uint16",
            scale=0.1,
            unit="%",
            alarm_high=80,
            register_type="holding",
            word_order="big",
        )
    ]
    db.add(device)
    db.commit()
    return device.id


def test_cycle_ingests_and_publishes(db):
    seed(db)
    publisher = RecordingPublisher()
    worker = Worker(
        get_settings(),
        publisher,
        reader_factory=lambda d: FakeReader({"holding": {0: 900}, "input": {}}),
    )
    assert asyncio.run(worker.run_cycle()) == 1
    db.expire_all()
    assert db.scalar(select(Measurement.value)) == 90.0
    assert db.scalar(select(Device.online)) is True
    topics = [t for t, _ in publisher.messages]
    assert "plant/telemetry/plc/level" in topics
    assert "plant/telemetry/plc/level/alarm" in topics


def test_offline_device_marked_and_backed_off(db):
    seed(db)
    worker = Worker(
        get_settings(), NullPublisher(), reader_factory=lambda d: FakeReader({}, fail=True)
    )
    assert asyncio.run(worker.run_cycle()) == 0
    db.expire_all()
    assert db.scalar(select(Device.online)) is False
    assert [s.backoff for s in worker._states.values()] == [get_settings().poll_interval_s]
    assert asyncio.run(worker.run_cycle()) == 0


def seed_devices(db, count, tags=1, **tag_fields):
    """Devices plc0..n on separate hosts, each with tags t0..n on adjacent registers."""
    for i in range(count):
        device = Device(name=f"plc{i}", host=f"10.0.0.{i}", port=502, unit_id=1)
        device.tags = [Tag(name=f"t{k}", address=k * 2, **tag_fields) for k in range(tags)]
        db.add(device)
    db.commit()


class SlowReader(FakeReader):
    async def read(self, *args):
        await asyncio.sleep(0.1)
        return await super().read(*args)


def test_devices_are_polled_concurrently_with_reused_clients(db):
    seed_devices(db, 6)
    built = []

    def factory(device):
        built.append(device.name)
        return SlowReader({"holding": {0: 5}, "input": {}})

    worker = Worker(get_settings(), NullPublisher(), reader_factory=factory)

    async def two_cycles():
        started = time.perf_counter()
        counts = [await worker.run_cycle(), await worker.run_cycle()]
        return counts, time.perf_counter() - started

    counts, elapsed = asyncio.run(two_cycles())
    assert counts == [6, 6]
    assert elapsed < 0.6  # one at a time would take at least 1.2 s
    assert len(built) == 6


def test_devices_behind_one_gateway_take_turns(db):
    seed_devices(db, 3)
    for device in db.scalars(select(Device)):
        device.host = "gateway"
    db.commit()
    busy = 0
    most = 0

    class Counting(FakeReader):
        async def read(self, *args):
            nonlocal busy, most
            busy += 1
            most = max(most, busy)
            await asyncio.sleep(0.01)
            busy -= 1
            return await super().read(*args)

    worker = Worker(
        get_settings(),
        NullPublisher(),
        reader_factory=lambda d: Counting({"holding": {0: 5}, "input": {}}),
    )
    assert asyncio.run(worker.run_cycle()) == 3
    assert most == 1


def test_non_finite_value_only_loses_its_own_tag(db):
    seed_devices(db, 2, tags=2, data_type="float32")
    good, nan = encode(4.5, "float32"), encode(float("nan"), "float32")
    memory = {"plc0": [*nan, *good], "plc1": [*good, *good]}
    worker = Worker(
        get_settings(),
        NullPublisher(),
        reader_factory=lambda d: FakeReader(
            {"holding": dict(enumerate(memory[d.name])), "input": {}}
        ),
    )
    assert asyncio.run(worker.run_cycle()) == 3
    assert db.scalars(select(Measurement.value)).all() == [4.5, 4.5, 4.5]
    assert db.scalars(select(Device.online)).all() == [True, True]


def test_unexpected_error_stays_with_its_device(db):
    seed_devices(db, 2)

    class Broken(FakeReader):
        async def read(self, *args):
            raise RuntimeError("bug")

    worker = Worker(
        get_settings(),
        NullPublisher(),
        reader_factory=lambda d: (Broken if d.name == "plc0" else FakeReader)(
            {"holding": {0: 5}, "input": {}}
        ),
    )
    assert asyncio.run(worker.run_cycle()) == 1
    online = dict(db.execute(select(Device.name, Device.online)).all())
    assert online == {"plc0": False, "plc1": True}


def test_changed_address_gets_a_new_client(db):
    seed_devices(db, 1)
    hosts = []

    def factory(device):
        hosts.append(device.host)
        return FakeReader({"holding": {0: 5}, "input": {}}, fail=device.host == "10.0.0.0")

    worker = Worker(get_settings(), NullPublisher(), reader_factory=factory)
    assert asyncio.run(worker.run_cycle()) == 0
    db.scalar(select(Device)).host = "10.0.0.99"
    db.commit()
    assert asyncio.run(worker.run_cycle()) == 1  # not held back by the old address's backoff
    assert hosts == ["10.0.0.0", "10.0.0.99"]


def test_statement_count_does_not_grow_with_tags(db):
    seed_devices(db, 1, tags=20, deadband=1.0, alarm_high=80)
    worker = Worker(
        get_settings(),
        NullPublisher(),
        reader_factory=lambda d: FakeReader({"holding": dict.fromkeys(range(40), 5), "input": {}}),
    )
    asyncio.run(worker.run_cycle())
    statements = []
    event.listen(get_engine(), "before_cursor_execute", lambda *args: statements.append(args[2]))
    asyncio.run(worker.run_cycle())
    assert len(statements) <= 5
    assert len(db.scalars(select(Measurement)).all()) == 20  # unchanged values are not stored


class Database:
    """Lets a test take the worker's database away and bring it back."""

    def __init__(self, monkeypatch):
        self.up = True
        monkeypatch.setattr("telemetry_gateway.worker.session_factory", self)

    def __call__(self):
        if not self.up:
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))
        return session_factory()


@pytest.fixture
def database(monkeypatch):
    return Database(monkeypatch)


class CountingReader(FakeReader):
    """Register 0 counts the polls, so every sample can be told apart."""

    def __init__(self):
        super().__init__({"holding": {0: 0, 2: 0}, "input": {}})

    async def read(self, *args):
        self.memory["holding"][0] += 1
        return await super().read(*args)


def counting_worker(publisher=None, **settings):
    return Worker(
        get_settings().model_copy(update=settings),
        publisher or NullPublisher(),
        reader_factory=lambda d: CountingReader(),
    )


def run_cycles(worker, count):
    return [asyncio.run(worker.run_cycle()) for _ in range(count)]


def stored_values(db):
    return list(db.scalars(select(Measurement.value).order_by(Measurement.ts)))


def test_samples_survive_a_database_outage(db, database):
    seed_devices(db, 1)
    publisher = RecordingPublisher()
    worker = counting_worker(publisher)
    assert run_cycles(worker, 1) == [1]
    database.up = False
    assert run_cycles(worker, 3) == [0, 0, 0]
    assert worker.buffered == 3
    database.up = True
    assert run_cycles(worker, 1) == [4]
    assert worker.buffered == 0
    assert stored_values(db) == [1, 2, 3, 4, 5]
    assert [payload["value"] for _, payload in publisher.messages] == [1, 2, 3, 4, 5]


def test_a_long_backlog_is_stored_over_several_cycles(db, database):
    seed_devices(db, 1)
    worker = counting_worker(poll_interval_s=0)  # no time for more than one poll per save
    run_cycles(worker, 1)
    database.up = False
    run_cycles(worker, 5)
    database.up = True
    assert run_cycles(worker, 1) == [2]
    assert worker.buffered == 4
    run_cycles(worker, 4)
    assert stored_values(db) == list(range(1, 12))


def test_full_buffer_drops_the_oldest_samples(db, database):
    seed_devices(db, 2)
    worker = counting_worker(buffer_max_samples=4)
    run_cycles(worker, 1)
    database.up = False
    run_cycles(worker, 5)
    assert worker.buffered == 4
    database.up = True
    run_cycles(worker, 1)
    assert stored_values(db) == [1, 1, 5, 5, 6, 6, 7, 7]


def test_buffered_samples_of_a_deleted_tag_do_not_block_the_others(db, database):
    seed_devices(db, 1, tags=2)
    worker = counting_worker()
    run_cycles(worker, 1)
    database.up = False
    run_cycles(worker, 2)
    db.delete(db.scalar(select(Tag).where(Tag.name == "t1")))
    db.commit()
    database.up = True
    run_cycles(worker, 1)
    assert worker.buffered == 0
    kept = select(Measurement.value).where(Measurement.tag_id == select(Tag.id).scalar_subquery())
    assert db.scalars(kept.order_by(Measurement.ts)).all() == [1, 2, 3, 4]


def test_buffered_samples_survive_a_new_address(db, database):
    seed_devices(db, 1)
    worker = counting_worker()
    run_cycles(worker, 1)
    database.up = False
    run_cycles(worker, 2)
    db.scalar(select(Device)).host = "10.0.0.99"
    db.commit()
    database.up = True
    run_cycles(worker, 1)
    assert stored_values(db) == [1, 2, 3, 1]


def test_run_saves_waiting_samples_and_purges(db, database, tmp_path):
    seed_devices(db, 1)
    tag_id = db.scalar(select(Tag.id))
    db.add(Measurement(tag_id=tag_id, ts=datetime.now(UTC) - timedelta(days=40), value=99))
    db.commit()
    heartbeat = tmp_path / "heartbeat"
    worker = counting_worker(
        poll_interval_s=0.05, retention_days=30, worker_heartbeat_file=str(heartbeat)
    )

    async def scenario():
        task = asyncio.create_task(worker.run())
        await asyncio.sleep(0.3)
        database.up = False
        while not worker.buffered:
            await asyncio.sleep(0.01)
        database.up = True
        worker.stop()
        await task

    asyncio.run(scenario())
    values = stored_values(db)
    assert values == list(range(1, len(values) + 1))
    assert worker.buffered == 0
    assert heartbeat_is_fresh(worker.settings)


def test_heartbeat_check(tmp_path):
    path = tmp_path / "heartbeat"
    settings = get_settings().model_copy(update={"worker_heartbeat_file": str(path)})
    assert not heartbeat_is_fresh(settings)
    path.touch()
    assert heartbeat_is_fresh(settings)
    old = time.time() - 600
    os.utime(path, (old, old))
    assert not heartbeat_is_fresh(settings)


def test_read_only_database_counts_as_an_outage(db, monkeypatch):
    """After a switch to the standby, reading works but every write is refused."""
    seed_devices(db, 1)
    publisher = RecordingPublisher()
    worker = counting_worker(publisher)

    def refuse(self, samples):
        raise InternalError("INSERT", {}, Exception("read-only transaction"))

    with monkeypatch.context() as patch:
        patch.setattr(IngestService, "ingest_batch", refuse)
        run_cycles(worker, 2)
    assert worker.buffered == 2
    run_cycles(worker, 1)
    assert worker.buffered == 0
    assert len(stored_values(db)) == 3


def test_device_switched_off_while_polled_stays_offline(db):
    seed(db)

    class SwitchedOff(FakeReader):
        async def read(self, *args):
            with session_factory()() as other:
                other.execute(update(Device).values(enabled=False, online=False))
                other.commit()
            return await super().read(*args)

    reader = SwitchedOff({"holding": {0: 100}, "input": {}})
    asyncio.run(Worker(get_settings(), NullPublisher(), lambda d: reader).run_cycle())
    db.expire_all()
    assert db.scalar(select(Device.online)) is False


class HangingReader(FakeReader):
    async def read(self, *args):
        await asyncio.sleep(60)
        return await super().read(*args)


def test_a_slow_device_does_not_slow_down_the_others(db, tmp_path):
    seed_devices(db, 2)

    def factory(device):
        if device.name == "plc0":
            return HangingReader({"holding": {0: 5}, "input": {}})
        return CountingReader()

    heartbeat = tmp_path / "heartbeat"
    settings = {"poll_interval_s": 0.1, "worker_heartbeat_file": str(heartbeat)}
    worker = Worker(
        get_settings().model_copy(update=settings), NullPublisher(), reader_factory=factory
    )

    async def scenario():
        task = asyncio.create_task(worker.run())
        await asyncio.sleep(1)
        worker.stop()
        await asyncio.wait_for(task, 5)  # the hanging poll does not hold up the shutdown

    asyncio.run(scenario())
    assert len(stored_values(db)) >= 5
    assert heartbeat_is_fresh(worker.settings)


def test_a_poll_that_never_ends_counts_as_offline(db, monkeypatch):
    seed_devices(db, 1)
    db.execute(update(Device).values(online=True))
    db.commit()
    monkeypatch.setattr("telemetry_gateway.worker.POLL_LIMIT_S", 0.05)
    worker = Worker(
        get_settings(),
        NullPublisher(),
        reader_factory=lambda d: HangingReader({"holding": {0: 5}, "input": {}}),
    )
    assert run_cycles(worker, 1) == [0]
    db.expire_all()
    assert db.scalar(select(Device.online)) is False


def test_a_running_poll_is_dropped_when_the_address_changes(db):
    seed_devices(db, 1)

    def factory(device):
        kind = FakeReader if device.unit_id == 2 else HangingReader
        return kind({"holding": {0: 5}, "input": {}})

    worker = Worker(get_settings(), NullPublisher(), reader_factory=factory)

    async def scenario():
        first = await worker.run_cycle(0.05)
        db.scalar(select(Device)).unit_id = 2
        db.commit()
        return first, await worker.run_cycle(5)

    assert asyncio.run(scenario()) == (0, 1)


def test_a_tag_deleted_during_a_long_poll_is_left_out(db):
    seed_devices(db, 1, tags=2)
    worker = Worker(
        get_settings(),
        NullPublisher(),
        reader_factory=lambda d: SlowReader({"holding": {0: 5, 2: 6}, "input": {}}),
    )

    async def scenario():
        await worker.run_cycle(0.01)
        db.delete(db.scalar(select(Tag).where(Tag.name == "t1")))
        db.commit()
        return await worker.run_cycle(5)

    assert asyncio.run(scenario()) == 1
    assert stored_values(db) == [5]
