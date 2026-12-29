"""Application settings loaded from environment variables (12-factor style)."""

from functools import lru_cache
from pathlib import Path
from tempfile import gettempdir

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    app_env: str = "development"
    log_level: str = "INFO"
    # Required. There is no usable default, so the service cannot start with a known key.
    api_key: str = Field(default="", validate_default=True)
    database_url: str = "sqlite:///./dev.db"

    mqtt_enabled: bool = True
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    mqtt_topic_prefix: str = "plant/telemetry"
    mqtt_client_id: str = "telemetry-gateway"  # must be unique per broker
    mqtt_tls: bool = False
    mqtt_ca_file: str | None = None  # None trusts the system's certificate authorities
    mqtt_cert_file: str | None = None  # client certificate, if the broker asks for one
    mqtt_key_file: str | None = None

    poll_interval_s: float = Field(default=2.0, gt=0.05)
    modbus_timeout_s: float = Field(default=2.0, gt=0)
    max_backoff_s: float = 30.0
    # Samples kept in memory while the database is unavailable; the oldest are dropped first.
    buffer_max_samples: int = Field(default=500_000, ge=0)
    # Measurements older than this are deleted. 0 keeps everything.
    retention_days: int = Field(default=0, ge=0)
    worker_heartbeat_file: str = str(Path(gettempdir()) / "telemetry-worker.heartbeat")

    sim_host: str = "0.0.0.0"  # noqa: S104 (inside a container)
    sim_port: int = 5020

    @field_validator("api_key")
    @classmethod
    def reject_missing_or_placeholder_key(cls, v: str) -> str:
        if len(v) < 8 or v == "dev-insecure-key" or v.startswith("change-me"):
            raise ValueError(
                "set API_KEY to a long random value, for example from: openssl rand -hex 32"
            )
        return v

    @model_validator(mode="after")
    def reject_certificates_without_tls(self) -> "Settings":
        if not self.mqtt_tls and (self.mqtt_ca_file or self.mqtt_cert_file or self.mqtt_key_file):
            raise ValueError("MQTT certificate files are set, but MQTT_TLS is not true")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
