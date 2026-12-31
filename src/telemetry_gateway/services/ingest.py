"""Store samples: deadband filtering, alarm handling and publishing."""

from collections.abc import Iterable
from datetime import UTC, datetime

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from telemetry_gateway.db.models import Alarm, Measurement, Tag
from telemetry_gateway.services import alarms
from telemetry_gateway.services.publisher import Publisher


class IngestService:
    def __init__(self, db: Session, publisher: Publisher, topic_prefix: str) -> None:
        self.db = db
        self.publisher = publisher
        self.prefix = topic_prefix.rstrip("/")
        self._outbox: list[tuple[str, dict]] = []

    def ingest(self, tag: Tag, value: float, ts: datetime | None = None) -> bool:
        """Returns True if the sample was stored (outside deadband).

        A sample older than what is known about the tag completes the history. It says nothing
        about the present, so it does not touch the alarms.
        """
        if ts and self._is_history(tag, ts):
            self.db.add(Measurement(tag_id=tag.id, ts=ts, value=value))
            self.db.commit()
            return True
        return self.ingest_batch([(tag, value, ts or datetime.now(UTC))]) == 1

    def _is_history(self, tag: Tag, ts: datetime) -> bool:
        newer_value = exists().where(Measurement.tag_id == tag.id, Measurement.ts > ts)
        newer_alarm = exists().where(
            Alarm.tag_id == tag.id, or_(Alarm.raised_at > ts, Alarm.cleared_at > ts)
        )
        return bool(self.db.scalar(select(or_(newer_value, newer_alarm))))

    def ingest_batch(self, samples: Iterable[tuple[Tag, float, datetime]]) -> int:
        """Store samples in one transaction and return how many were outside their deadband.

        Expects at most one sample per tag. Messages are published only after the commit, so
        subscribers never see a value that was not stored.
        """
        samples = list(samples)
        previous = self._previous_values([tag for tag, _, _ in samples])
        active = self._active_alarms([tag for tag, _, _ in samples])
        stored = 0
        self._outbox.clear()
        for tag, value, ts in samples:
            if alarms.outside_deadband(previous.get(tag.id), value, tag.deadband):
                self.db.add(Measurement(tag_id=tag.id, ts=ts, value=value))
                stored += 1
                self._outbox.append(
                    (
                        f"{self.prefix}/{tag.device.name}/{tag.name}",
                        {"ts": ts.isoformat(), "value": value, "unit": tag.unit, "quality": "good"},
                    )
                )
            self._handle_alarms(tag, value, ts, active.get(tag.id, []))
        self.db.commit()
        for topic, payload in self._outbox:
            self.publisher.publish(topic, payload)
        return stored

    def _previous_values(self, tags: list[Tag]) -> dict[int, float | None]:
        """Latest stored value of each tag that has a deadband, in one query."""
        ids = [tag.id for tag in tags if tag.deadband > 0]
        if not ids:
            return {}
        # A correlated subquery needs one index lookup per tag; ranking would scan the history.
        latest = (
            select(Measurement.value)
            .where(Measurement.tag_id == Tag.id)
            .order_by(Measurement.ts.desc(), Measurement.id.desc())
            .limit(1)
            .correlate(Tag)
            .scalar_subquery()
        )
        return {
            tag_id: value
            for tag_id, value in self.db.execute(select(Tag.id, latest).where(Tag.id.in_(ids)))
        }

    def _active_alarms(self, tags: list[Tag]) -> dict[int, list[Alarm]]:
        found: dict[int, list[Alarm]] = {}
        query = select(Alarm).where(Alarm.tag_id.in_([t.id for t in tags]), Alarm.active.is_(True))
        for alarm in self.db.scalars(query):
            found.setdefault(alarm.tag_id, []).append(alarm)
        return found

    def _handle_alarms(self, tag: Tag, value: float, ts: datetime, active: list[Alarm]) -> None:
        decision = alarms.evaluate(
            value, tag.alarm_low, tag.alarm_high, tag.alarm_hysteresis, {a.kind for a in active}
        )
        for alarm in active:
            if alarm.kind in decision.clear_kinds:
                alarm.active = False
                alarm.cleared_at = ts
                self._queue_alarm(tag, alarm, "cleared")
        if decision.raise_kind:
            alarm = Alarm(
                tag_id=tag.id,
                kind=decision.raise_kind,
                value=value,
                limit=decision.limit,
                raised_at=ts,
            )
            self.db.add(alarm)
            self._queue_alarm(tag, alarm, "raised")

    def _queue_alarm(self, tag: Tag, alarm: Alarm, state: str) -> None:
        self._outbox.append(
            (
                f"{self.prefix}/{tag.device.name}/{tag.name}/alarm",
                {"state": state, "kind": alarm.kind, "value": alarm.value, "limit": alarm.limit},
            )
        )
