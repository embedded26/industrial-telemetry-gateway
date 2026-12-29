"""Requests that a client gets wrong are refused; they never crash the service."""

import pytest

BIG_ID = 2**40  # does not fit into the 32-bit column of PostgreSQL


@pytest.mark.parametrize("key", ["schlüssel", "\xff" * 20, ""])
def test_key_that_is_not_ascii_is_refused(client, key):
    r = client.get("/api/v1/devices", headers={"X-API-Key": key.encode("latin-1")})
    assert r.status_code == 401


def test_id_out_of_range_is_a_client_error(client):
    assert client.get(f"/api/v1/devices/{BIG_ID}").status_code in (404, 422)


def test_rejected_infinity_is_reported(client):
    r = client.post(
        "/api/v1/devices",
        content='{"name": Infinity}',
        headers={"Content-Type": "application/json"},
    )
    assert r.status_code == 422


@pytest.mark.parametrize("sent", ["length", "chunks"])
def test_large_body_without_the_key_is_refused(client, sent):
    body = b" " * (1024 * 1024 + 1)
    content = body if sent == "length" else iter([body[:1000], body[1000:]])
    r = client.post("/api/v1/devices", content=content, headers={"X-API-Key": "wrong"})
    assert r.status_code == 413


@pytest.mark.parametrize("field", ["host", "port", "unit_id", "enabled"])
def test_device_fields_cannot_be_emptied(client, field):
    device = client.post("/api/v1/devices", json={"name": "plc", "host": "h"}).json()
    r = client.patch(f"/api/v1/devices/{device['id']}", json={field: None})
    assert r.status_code == 422
    assert field in r.json()["detail"][0]["msg"]


def test_tag_cannot_take_the_name_of_another(client):
    device = client.post("/api/v1/devices", json={"name": "plc", "host": "h"}).json()
    url = f"/api/v1/devices/{device['id']}/tags"
    client.post(url, json={"name": "a", "address": 0})
    b = client.post(url, json={"name": "b", "address": 1}).json()
    r = client.put(f"/api/v1/tags/{b['id']}", json={"name": "a", "address": 1})
    assert r.status_code == 409


@pytest.mark.parametrize(
    "ts", ["2999-01-01T00:00:00Z", "2999-01-01T00:00:00", "0001-01-01T00:00:00+14:00"]
)
def test_sample_from_an_impossible_time_is_refused(client, ts):
    device = client.post("/api/v1/devices", json={"name": "plc", "host": "h"}).json()
    tag = client.post(
        f"/api/v1/devices/{device['id']}/tags", json={"name": "a", "address": 0, "deadband": 5}
    ).json()
    r = client.post(f"/api/v1/tags/{tag['id']}/samples", json={"value": 1, "ts": ts})
    assert r.status_code == 422
