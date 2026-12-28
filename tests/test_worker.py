import asyncio
import time

from sqlalchemy import event, select

from telemetry_gateway.config import get_settings
from telemetry_gateway.db.models import Device, Measurement, Tag
from telemetry_gateway.db.session import get_engine
from telemetry_gateway.services.codec import encode
from telemetry_gateway.services.publisher import NullPublisher
from telemetry_gateway.worker import Worker
from tests.test_poller import FakeReader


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
    publisher = NullPublisher()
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
