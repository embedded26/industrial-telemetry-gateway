"""Store a sample: deadband filtering, alarm handling and publishing."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from telemetry_gateway.db.models import Alarm, Measurement, Tag
from telemetry_gateway.services import alarms
from telemetry_gateway.services.publisher import Publisher


class IngestService:
    def __init__(self, db: Session, publisher: Publisher, topic_prefix: str) -> None:
        self.db = db
        self.publisher = publisher
        self.prefix = topic_prefix.rstrip("/")
        self._last: dict[int, float] = {}

    def _previous(self, tag_id: int) -> float | None:
        if tag_id in self._last:
            return self._last[tag_id]
        row = self.db.scalar(
            select(Measurement.value)
            .where(Measurement.tag_id == tag_id)
            .order_by(Measurement.ts.desc(), Measurement.id.desc())
            .limit(1)
        )
        return row

    def ingest(self, tag: Tag, value: float, ts: datetime | None = None) -> bool:
        """Returns True if the sample was stored (outside deadband)."""
        ts = ts or datetime.now(UTC)
        stored = False
        if alarms.outside_deadband(self._previous(tag.id), value, tag.deadband):
            self.db.add(Measurement(tag_id=tag.id, ts=ts, value=value))
            self._last[tag.id] = value
            stored = True
            self.publisher.publish(
                f"{self.prefix}/{tag.device.name}/{tag.name}",
                {"ts": ts.isoformat(), "value": value, "unit": tag.unit, "quality": "good"},
            )
        self._handle_alarms(tag, value, ts)
        self.db.commit()
        return stored

    def _handle_alarms(self, tag: Tag, value: float, ts: datetime) -> None:
        active = list(
            self.db.scalars(select(Alarm).where(Alarm.tag_id == tag.id, Alarm.active.is_(True)))
        )
        decision = alarms.evaluate(
            value, tag.alarm_low, tag.alarm_high, tag.alarm_hysteresis, {a.kind for a in active}
        )
        for alarm in active:
            if alarm.kind in decision.clear_kinds:
                alarm.active = False
                alarm.cleared_at = ts
                self._publish_alarm(tag, alarm, "cleared")
        if decision.raise_kind:
            alarm = Alarm(
                tag_id=tag.id,
                kind=decision.raise_kind,
                value=value,
                limit=decision.limit,
                raised_at=ts,
            )
            self.db.add(alarm)
            self.db.flush()
            self._publish_alarm(tag, alarm, "raised")

    def _publish_alarm(self, tag: Tag, alarm: Alarm, state: str) -> None:
        self.publisher.publish(
            f"{self.prefix}/{tag.device.name}/{tag.name}/alarm",
            {"state": state, "kind": alarm.kind, "value": alarm.value, "limit": alarm.limit},
        )
