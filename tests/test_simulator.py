"""The simulator must serve live values to the same client the worker uses."""

import asyncio
import socket

from pymodbus.server import ModbusTcpServer

from telemetry_gateway.services.codec import decode
from telemetry_gateway.services.poller import PymodbusReader
from telemetry_gateway.simulator import build_device


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def _read_process_registers() -> list[int]:
    port = _free_port()
    server = ModbusTcpServer(build_device(), address=("127.0.0.1", port))
    await server.serve_forever(background=True)
    reader = PymodbusReader("127.0.0.1", port, 2.0)
    try:
        assert await reader.connect()
        return await reader.read("holding", 0, 10, 1)
    finally:
        reader.close()
        await server.shutdown()


def test_simulator_serves_process_values():
    regs = asyncio.run(_read_process_registers())
    assert 25 <= decode(regs[0:1], "uint16", "big") * 0.1 <= 85  # tank level, %
    assert 3 <= decode(regs[4:6], "float32", "big") <= 5  # line pressure, bar
    assert decode(regs[6:8], "uint32", "big") == 12_000  # run hours
