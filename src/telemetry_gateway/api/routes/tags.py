from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from telemetry_gateway.config import get_settings
from telemetry_gateway.db.models import Alarm, Measurement, Tag
from telemetry_gateway.db.session import get_db
from telemetry_gateway.schemas import (
    AggregateOut,
    AlarmOut,
    ManualSample,
    MeasurementOut,
    TagCreate,
    TagOut,
)
from telemetry_gateway.services.ingest import IngestService
from telemetry_gateway.services.publisher import NullPublisher

router = APIRouter(prefix="/api/v1", tags=["tags"])


def _get_tag(db: Session, tag_id: int) -> Tag:
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "tag not found")
    return tag


@router.get("/tags/{tag_id}", response_model=TagOut)
def get_tag(tag_id: int, db: Session = Depends(get_db)):
    return _get_tag(db, tag_id)


@router.put("/tags/{tag_id}", response_model=TagOut)
def replace_tag(tag_id: int, body: TagCreate, db: Session = Depends(get_db)):
    tag = _get_tag(db, tag_id)
    for key, value in body.model_dump().items():
        setattr(tag, key, value)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "tag name already exists on device") from None
    db.refresh(tag)
    return tag


@router.delete("/tags/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(tag_id: int, db: Session = Depends(get_db)):
    db.delete(_get_tag(db, tag_id))
    db.commit()


@router.get("/tags/{tag_id}/measurements", response_model=list[MeasurementOut])
def measurements(
    tag_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(default=500, ge=1, le=10_000),
    db: Session = Depends(get_db),
):
    _get_tag(db, tag_id)
    q = select(Measurement).where(Measurement.tag_id == tag_id)
    if start:
        q = q.where(Measurement.ts >= start)
    if end:
        q = q.where(Measurement.ts <= end)
    return db.scalars(q.order_by(Measurement.ts.desc()).limit(limit)).all()


@router.get("/tags/{tag_id}/aggregate", response_model=AggregateOut)
def aggregate(
    tag_id: int,
    start: datetime | None = None,
    end: datetime | None = None,
    db: Session = Depends(get_db),
):
    _get_tag(db, tag_id)
    q = select(
        func.count(Measurement.id),
        func.min(Measurement.value),
        func.max(Measurement.value),
        func.avg(Measurement.value),
        func.min(Measurement.ts),
        func.max(Measurement.ts),
    ).where(Measurement.tag_id == tag_id)
    if start:
        q = q.where(Measurement.ts >= start)
    if end:
        q = q.where(Measurement.ts <= end)
    count, vmin, vmax, avg, first, last = db.execute(q).one()
    return AggregateOut(
        tag_id=tag_id, count=count, min=vmin, max=vmax, avg=avg, first_ts=first, last_ts=last
    )


@router.post("/tags/{tag_id}/samples", status_code=status.HTTP_202_ACCEPTED)
def manual_sample(tag_id: int, body: ManualSample, db: Session = Depends(get_db)):
    """Inject a sample (manual entry or testing). Goes through the same alarm pipeline."""
    tag = _get_tag(db, tag_id)
    stored = IngestService(db, NullPublisher(), get_settings().mqtt_topic_prefix).ingest(
        tag, body.value, body.ts
    )
    return {"stored": stored}


@router.get("/alarms", response_model=list[AlarmOut])
def list_alarms(active: bool | None = None, db: Session = Depends(get_db)):
    q = select(Alarm).order_by(Alarm.raised_at.desc())
    if active is not None:
        q = q.where(Alarm.active.is_(active))
    return db.scalars(q.limit(1000)).all()


@router.post("/alarms/{alarm_id}/ack", response_model=AlarmOut)
def acknowledge(alarm_id: int, db: Session = Depends(get_db)):
    alarm = db.get(Alarm, alarm_id)
    if alarm is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "alarm not found")
    alarm.acknowledged = True
    db.commit()
    db.refresh(alarm)
    return alarm
