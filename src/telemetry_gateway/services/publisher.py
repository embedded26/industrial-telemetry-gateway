"""MQTT publisher with a no-op fallback so the gateway runs without a broker."""

import json
import logging
from typing import Protocol

from telemetry_gateway.config import Settings

log = logging.getLogger(__name__)


class Publisher(Protocol):
    def publish(self, topic: str, payload: dict) -> None: ...
    def close(self) -> None: ...


class NullPublisher:
    def __init__(self) -> None:
        self.messages: list[tuple[str, dict]] = []

    def publish(self, topic: str, payload: dict) -> None:
        self.messages.append((topic, payload))

    def close(self) -> None:
        pass


class MqttPublisher:
    def __init__(self, settings: Settings) -> None:
        import paho.mqtt.client as mqtt

        self._client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="telemetry-gateway")
        if settings.mqtt_username:
            self._client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
        self._client.loop_start()

    def publish(self, topic: str, payload: dict) -> None:
        info = self._client.publish(topic, json.dumps(payload, default=str), qos=1)
        if info.rc != 0:
            log.warning("mqtt publish failed rc=%s topic=%s", info.rc, topic)

    def close(self) -> None:
        self._client.loop_stop()
        self._client.disconnect()


def build_publisher(settings: Settings) -> Publisher:
    if not settings.mqtt_enabled:
        return NullPublisher()
    try:
        return MqttPublisher(settings)
    except Exception:  # broker unreachable at start-up should not stop acquisition
        log.exception("MQTT unavailable, falling back to NullPublisher")
        return NullPublisher()
