import asyncio

from sqlalchemy import select

from telemetry_gateway.config import get_settings
from telemetry_gateway.db.models import Device, Measurement, Tag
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
    assert worker._backoff
