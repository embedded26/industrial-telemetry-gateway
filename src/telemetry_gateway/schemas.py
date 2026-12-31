"""Pydantic request/response models with validation rules."""

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, field_validator, model_validator

from telemetry_gateway.config import get_settings

DataType = Literal["uint16", "int16", "uint32", "int32", "float32"]
CLOCK_TOLERANCE = timedelta(minutes=5)
ONLINE_LIMIT_S = 300.0


class DeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    host: str = Field(min_length=1, max_length=255)
    port: int = Field(default=502, ge=1, le=65535)
    unit_id: int = Field(default=1, ge=0, le=247)
    enabled: bool = True


class DeviceUpdate(BaseModel):
    host: str | None = Field(default=None, min_length=1, max_length=255)
    port: int | None = Field(default=None, ge=1, le=65535)
    unit_id: int | None = Field(default=None, ge=0, le=247)
    enabled: bool | None = None

    @model_validator(mode="after")
    def refuse_null(self) -> "DeviceUpdate":
        """Leave a field out to keep it. None of them can be empty."""
        if empty := [name for name in self.model_fields_set if getattr(self, name) is None]:
            raise ValueError(f"must not be null: {', '.join(sorted(empty))}")
        return self


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    host: str
    port: int
    unit_id: int
    enabled: bool
    online: bool
    last_seen: datetime | None

    @model_validator(mode="after")
    def offline_when_nobody_polls(self) -> "DeviceOut":
        """The worker sets `online`. Without a running worker the last value would stay forever."""
        if self.online:
            limit = timedelta(seconds=ONLINE_LIMIT_S + 3 * get_settings().poll_interval_s)
            seen = self.last_seen
            if seen and not seen.tzinfo:
                seen = seen.replace(tzinfo=UTC)  # SQLite
            self.online = seen is not None and datetime.now(UTC) - seen < limit
        return self


class TagCreate(BaseModel):
    name: str = Field(min_length=1, max_length=64, pattern=r"^[a-zA-Z0-9_.-]+$")
    register_type: Literal["holding", "input"] = "holding"
    address: int = Field(ge=0, le=65535)
    data_type: DataType = "uint16"
    word_order: Literal["big", "little"] = "big"
    scale: FiniteFloat = 1.0
    offset: FiniteFloat = 0.0
    unit: str = Field(default="", max_length=16)
    deadband: FiniteFloat = Field(default=0.0, ge=0)
    alarm_low: FiniteFloat | None = None
    alarm_high: FiniteFloat | None = None
    alarm_hysteresis: FiniteFloat = Field(default=0.0, ge=0)

    @model_validator(mode="after")
    def check_limits(self) -> "TagCreate":
        if (
            self.alarm_low is not None
            and self.alarm_high is not None
            and self.alarm_low >= self.alarm_high
        ):
            raise ValueError("alarm_low must be lower than alarm_high")
        return self


class TagOut(TagCreate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    device_id: int


class MeasurementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    ts: datetime
    value: float
    quality: str


class AggregateOut(BaseModel):
    tag_id: int
    count: int
    min: float | None
    max: float | None
    avg: float | None
    first_ts: datetime | None
    last_ts: datetime | None


class AlarmOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    tag_id: int
    kind: str
    value: float
    limit: float
    active: bool
    acknowledged: bool
    raised_at: datetime
    cleared_at: datetime | None


class ManualSample(BaseModel):
    value: FiniteFloat
    ts: datetime | None = None

    @field_validator("ts")
    @classmethod
    def not_in_the_future(cls, ts: datetime | None) -> datetime | None:
        """Such a sample would stay the latest one and hide the real values until then."""
        if ts is None:
            return None
        try:
            ts = (ts if ts.tzinfo else ts.replace(tzinfo=UTC)).astimezone(UTC)
        except OverflowError:
            raise ValueError("ts is out of range") from None
        if ts > datetime.now(UTC) + CLOCK_TOLERANCE:
            raise ValueError("ts is in the future, check the clock")
        return ts
