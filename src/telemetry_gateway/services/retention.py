"""Delete measurements that are older than the retention period."""

from datetime import datetime

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from telemetry_gateway.db.models import Measurement, Tag

BATCH = 5_000


def purge_measurements(db: Session, before: datetime, batch: int = BATCH) -> int:
    """Delete measurements older than `before` and return how many were deleted.

    The newest value of each tag stays, however old it is: an unchanged value is stored only
    once, so it is still the current one. Works in small transactions, tag by tag, to use the
    index and to keep locks short.
    """
    total = 0
    for tag_id in db.scalars(select(Tag.id)).all():
        newest = db.scalar(select(func.max(Measurement.ts)).where(Measurement.tag_id == tag_id))
        if newest is None:
            continue
        expired = (
            select(Measurement.id)
            .where(Measurement.tag_id == tag_id, Measurement.ts < before, Measurement.ts < newest)
            .limit(batch)
        )
        while True:
            ids = db.scalars(expired).all()
            if ids:
                db.execute(delete(Measurement).where(Measurement.id.in_(ids)))
            db.commit()
            total += len(ids)
            if len(ids) < batch:
                break
    return total
