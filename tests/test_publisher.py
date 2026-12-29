import logging

import pytest
from pydantic import ValidationError

from telemetry_gateway.config import Settings
from telemetry_gateway.services.publisher import MqttPublisher, NullPublisher, build_publisher


def settings(**values):
    # Port 1 on this machine refuses connections, like a broker that is down.
    return Settings(**{"mqtt_enabled": True, "mqtt_host": "127.0.0.1", "mqtt_port": 1} | values)


def test_messages_wait_while_the_broker_is_away_until_the_queue_is_full(monkeypatch, caplog):
    monkeypatch.setattr(MqttPublisher, "MAX_QUEUED", 3)
    publisher = build_publisher(settings())

    def drops_logged():  # the network thread logs too, at a moment of its own
        return len([r for r in caplog.records if "being dropped" in r.getMessage()])

    try:
        with caplog.at_level(logging.ERROR):
            for i in range(3):
                publisher.publish("t", {"value": i})
            assert drops_logged() == 0
            for i in range(5):
                publisher.publish("t", {"value": i})
        assert drops_logged() == 1
    finally:
        publisher.close()


def test_tls_verifies_the_broker(monkeypatch):
    import ssl

    publisher = build_publisher(settings(mqtt_tls=True))
    try:
        context = publisher._client._ssl_context
        assert context.verify_mode == ssl.CERT_REQUIRED
        assert context.check_hostname
    finally:
        publisher.close()


def test_a_missing_certificate_file_fails_at_startup():
    with pytest.raises(FileNotFoundError):
        build_publisher(settings(mqtt_tls=True, mqtt_ca_file="/no/such/ca.pem"))


def test_certificates_without_tls_are_refused():
    with pytest.raises(ValidationError, match="MQTT_TLS"):
        settings(mqtt_ca_file="ca.pem")


def test_disabled_mqtt_uses_no_client():
    assert isinstance(build_publisher(settings(mqtt_enabled=False)), NullPublisher)
