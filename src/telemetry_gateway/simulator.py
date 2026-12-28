"""Modbus TCP PLC simulator for demos and integration tests.

Exposes a small process (tank level, pump flow, motor temperature and pressure)
on holding registers 0..9. Values follow smooth waveforms with noise and an
occasional temperature excursion so alarms can be observed.

Register map (holding, unit 1):
  0  tank_level      uint16  x0.1  %
  1  pump_flow       uint16  x0.01 m3/h
  2  motor_temp      int16   x0.1  degC
  4  line_pressure   float32       bar   (registers 4-5, big word order)
  6  run_hours       uint32        h     (registers 6-7)
"""

import asyncio
import logging
import math
import random
import time

from pymodbus.constants import ExcCodes
from pymodbus.server import StartAsyncTcpServer
from pymodbus.simulator import DataType, SimData, SimDevice

from telemetry_gateway.config import get_settings
from telemetry_gateway.services.codec import encode

log = logging.getLogger("simulator")

READ_HOLDING_REGISTERS = 3


def process_values(t: float) -> dict[str, float]:
    excursion = 18.0 if int(t) % 60 >= 50 else 0.0
    return {
        "tank_level": 55 + 25 * math.sin(t / 20) + random.uniform(-0.5, 0.5),
        "pump_flow": 12 + 3 * math.sin(t / 7) + random.uniform(-0.2, 0.2),
        "motor_temp": 62 + 6 * math.sin(t / 30) + excursion + random.uniform(-0.3, 0.3),
        "line_pressure": 4.2 + 0.4 * math.sin(t / 11) + random.uniform(-0.02, 0.02),
        "run_hours": 12_000 + t / 3600,
    }


def to_registers(v: dict[str, float]) -> list[int]:
    regs = [0] * 10
    regs[0] = encode(round(v["tank_level"] * 10), "uint16")[0]
    regs[1] = encode(round(v["pump_flow"] * 100), "uint16")[0]
    regs[2] = encode(round(v["motor_temp"] * 10), "int16")[0]
    regs[4:6] = encode(v["line_pressure"], "float32")
    regs[6:8] = encode(int(v["run_hours"]), "uint32")
    return regs


def build_device() -> SimDevice:
    """Unit 1 with 100 holding registers, refreshed from the process model on each read."""
    start = time.monotonic()

    async def refresh(
        function_code: int,
        start_address: int,
        address: int,
        count: int,
        current_registers: list[int],
        set_values: list[int] | list[bool] | None,
    ) -> ExcCodes | None:
        if function_code == READ_HOLDING_REGISTERS:
            regs = to_registers(process_values(time.monotonic() - start))
            current_registers[: len(regs)] = regs
        return None

    def block() -> list[SimData]:
        return [SimData(0, values=[0] * 100, datatype=DataType.REGISTERS)]

    # Separate tables: coils, discrete inputs, holding registers, input registers.
    return SimDevice(id=1, simdata=([], [], block(), block()), action=refresh)


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = get_settings()
    log.info("simulator listening on %s:%s", settings.sim_host, settings.sim_port)
    await StartAsyncTcpServer(
        context=build_device(), address=(settings.sim_host, settings.sim_port)
    )


if __name__ == "__main__":
    asyncio.run(main())
