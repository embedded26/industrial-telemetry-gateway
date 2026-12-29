from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from telemetry_gateway.db.models import Device, Measurement, Tag
from telemetry_gateway.services.retention import purge_measurements

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def add_history(db, tag, ages_in_days):
    db.add_all(
        Measurement(tag_id=tag.id, ts=NOW - timedelta(days=age), value=age) for age in ages_in_days
    )
    db.commit()


def test_purge_keeps_recent_values_and_the_newest_of_each_tag(db):
    device = Device(name="plc", host="10.0.0.1")
    busy, still, empty = (Tag(name=n, address=i) for i, n in enumerate(["busy", "still", "empty"]))
    device.tags = [busy, still, empty]
    db.add(device)
    db.commit()
    add_history(db, busy, [100, 95, 92, 91, 90, 10, 1])
    add_history(db, still, [200, 150])  # unchanged since, so 150 is still the current value

    deleted = purge_measurements(db, before=NOW - timedelta(days=90), batch=2)

    assert deleted == 5
    values = select(Measurement.value).order_by(Measurement.value)
    assert db.scalars(values.where(Measurement.tag_id == busy.id)).all() == [1, 10, 90]
    assert db.scalars(values.where(Measurement.tag_id == still.id)).all() == [150]
