def create_device(client, name="plc-1"):
    r = client.post("/api/v1/devices", json={"name": name, "host": "10.0.0.5", "port": 502})
    assert r.status_code == 201, r.text
    return r.json()


def create_tag(client, device_id, **overrides):
    body = {
        "name": "temp",
        "address": 2,
        "data_type": "int16",
        "scale": 0.1,
        "unit": "degC",
        "alarm_high": 75,
        "alarm_hysteresis": 3,
    }
    body.update(overrides)
    r = client.post(f"/api/v1/devices/{device_id}/tags", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_health_is_public(client):
    client.headers.pop("X-API-Key")
    assert client.get("/health/live").json()["status"] == "ok"
    assert client.get("/health/ready").status_code == 200


def test_auth_required(client):
    client.headers["X-API-Key"] = "wrong"
    assert client.get("/api/v1/devices").status_code == 401


def test_device_crud(client):
    device = create_device(client)
    assert client.get(f"/api/v1/devices/{device['id']}").json()["host"] == "10.0.0.5"
    r = client.patch(f"/api/v1/devices/{device['id']}", json={"enabled": False})
    assert r.json()["enabled"] is False
    assert client.post("/api/v1/devices", json={"name": "plc-1", "host": "h"}).status_code == 409
    assert client.delete(f"/api/v1/devices/{device['id']}").status_code == 204
    assert client.get(f"/api/v1/devices/{device['id']}").status_code == 404


def test_validation_errors(client):
    assert (
        client.post("/api/v1/devices", json={"name": "bad name!", "host": "h"}).status_code == 422
    )
    device = create_device(client)
    r = client.post(
        f"/api/v1/devices/{device['id']}/tags",
        json={"name": "t", "address": 0, "alarm_low": 10, "alarm_high": 5},
    )
    assert r.status_code == 422


def test_sample_alarm_lifecycle(client):
    device = create_device(client)
    tag = create_tag(client, device["id"])
    for value in (70, 80, 74, 71):
        assert (
            client.post(f"/api/v1/tags/{tag['id']}/samples", json={"value": value}).status_code
            == 202
        )
    alarms = client.get("/api/v1/alarms").json()
    assert len(alarms) == 1
    assert alarms[0]["kind"] == "high" and alarms[0]["active"] is False
    ack = client.post(f"/api/v1/alarms/{alarms[0]['id']}/ack").json()
    assert ack["acknowledged"] is True


def test_non_finite_sample_is_rejected(client):
    tag = create_tag(client, create_device(client)["id"])
    r = client.post(
        f"/api/v1/tags/{tag['id']}/samples",
        content='{"value": NaN}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422


def test_measurements_and_aggregate(client):
    device = create_device(client)
    tag = create_tag(client, device["id"], deadband=1.0, alarm_high=None)
    for value in (10, 10.5, 12, 15):
        client.post(f"/api/v1/tags/{tag['id']}/samples", json={"value": value})
    rows = client.get(f"/api/v1/tags/{tag['id']}/measurements").json()
    assert sorted(r["value"] for r in rows) == [10, 12, 15]  # 10.5 filtered by deadband
    agg = client.get(f"/api/v1/tags/{tag['id']}/aggregate").json()
    assert agg["count"] == 3 and agg["max"] == 15 and agg["min"] == 10


def test_unknown_tag_404(client):
    assert client.get("/api/v1/tags/999/measurements").status_code == 404
