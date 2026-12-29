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
    def publish(self, topic: str, payload: dict) -> None:
        pass

    def close(self) -> None:
        pass


class MqttPublisher:
    """Publishes with QoS 1. While the broker is away, messages wait in a bounded queue."""

    MAX_QUEUED = 10_000

    def __init__(self, settings: Settings) -> None:
        import paho.mqtt.client as mqtt

        self._mqtt = mqtt
        self._dropping = False
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id=settings.mqtt_client_id
        )
        if settings.mqtt_username:
            self._client.username_pw_set(settings.mqtt_username, settings.mqtt_password)
        if settings.mqtt_tls:
            self._client.tls_set(
                ca_certs=settings.mqtt_ca_file,
                certfile=settings.mqtt_cert_file,
                keyfile=settings.mqtt_key_file,
            )
        self._client.on_connect = self._on_connect
        self._client.on_connect_fail = lambda *_: log.warning("mqtt broker unreachable")
        self._client.on_disconnect = self._on_disconnect
        self._client.max_queued_messages_set(self.MAX_QUEUED)
        self._client.reconnect_delay_set(min_delay=1, max_delay=30)
        self._client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
        self._client.loop_start()

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.error("mqtt broker refused the connection: %s", reason_code)
        else:
            log.info("mqtt connected")

    def _on_disconnect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            log.warning("mqtt connection lost: %s", reason_code)

    def publish(self, topic: str, payload: dict) -> None:
        info = self._client.publish(topic, json.dumps(payload, default=str), qos=1)
        # "Not connected" is no loss: the message is queued and sent after reconnecting.
        dropped = info.rc not in (self._mqtt.MQTT_ERR_SUCCESS, self._mqtt.MQTT_ERR_NO_CONN)
        if dropped and not self._dropping:  # log the change, not every message
            log.error("mqtt messages are being dropped rc=%s topic=%s", info.rc, topic)
        self._dropping = dropped

    def close(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()


def build_publisher(settings: Settings) -> Publisher:
    """An unreachable broker is retried in the background; wrong settings fail at start-up."""
    return MqttPublisher(settings) if settings.mqtt_enabled else NullPublisher()
