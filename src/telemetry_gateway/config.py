"""Application settings loaded from environment variables (12-factor style)."""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "development"
    log_level: str = "INFO"
    api_key: str = Field(default="dev-insecure-key", min_length=8)
    database_url: str = "sqlite:///./dev.db"

    mqtt_enabled: bool = True
    mqtt_host: str = "localhost"
    mqtt_port: int = 1883
    mqtt_username: str | None = None
    mqtt_password: str | None = None
    mqtt_topic_prefix: str = "plant/telemetry"

    poll_interval_s: float = Field(default=2.0, gt=0.05)
    modbus_timeout_s: float = Field(default=2.0, gt=0)
    max_backoff_s: float = 30.0

    sim_host: str = "0.0.0.0"
    sim_port: int = 5020


@lru_cache
def get_settings() -> Settings:
    return Settings()
