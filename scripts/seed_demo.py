"""Register the simulator PLC and its register map through the REST API.

Usage: API_URL=http://localhost:8000 API_KEY=... python3 scripts/seed_demo.py
Only uses the Python standard library so it runs anywhere.
"""

import json
import os
import sys
import urllib.error
import urllib.request

API_URL = os.environ.get("API_URL", "http://localhost:8000")
API_KEY = os.environ.get("API_KEY", "")

DEVICE = {
    "name": "plc-sim-01",
    "host": os.environ.get("SIM_HOST", "simulator"),
    "port": 5020,
    "unit_id": 1,
}
TAGS = [
    {
        "name": "tank_level",
        "address": 0,
        "data_type": "uint16",
        "scale": 0.1,
        "unit": "%",
        "deadband": 0.5,
        "alarm_low": 35,
        "alarm_high": 85,
        "alarm_hysteresis": 2,
    },
    {
        "name": "pump_flow",
        "address": 1,
        "data_type": "uint16",
        "scale": 0.01,
        "unit": "m3/h",
        "deadband": 0.1,
    },
    {
        "name": "motor_temp",
        "address": 2,
        "data_type": "int16",
        "scale": 0.1,
        "unit": "degC",
        "deadband": 0.2,
        "alarm_high": 75,
        "alarm_hysteresis": 3,
    },
    {
        "name": "line_pressure",
        "address": 4,
        "data_type": "float32",
        "unit": "bar",
        "deadband": 0.02,
        "alarm_low": 3.5,
        "alarm_high": 5.0,
        "alarm_hysteresis": 0.1,
    },
    {"name": "run_hours", "address": 6, "data_type": "uint32", "unit": "h"},
]


def call(method: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        API_URL + path,
        method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Content-Type": "application/json", "X-API-Key": API_KEY},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read() or b"{}")


def main() -> int:
    try:
        device = call("POST", "/api/v1/devices", DEVICE)
    except urllib.error.HTTPError as exc:
        if exc.code != 409:
            raise
        device = next(d for d in call("GET", "/api/v1/devices") if d["name"] == DEVICE["name"])
        print("device already exists, reusing id", device["id"])
    for tag in TAGS:
        try:
            call("POST", f"/api/v1/devices/{device['id']}/tags", tag)
            print("created tag", tag["name"])
        except urllib.error.HTTPError as exc:
            if exc.code != 409:
                raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
