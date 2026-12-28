"""The worker's real Modbus client against the demo PLC, over a local TCP connection."""

import asyncio

from pymodbus.server import ModbusTcpServer

from telemetry_gateway.db.models import Device, Tag
from telemetry_gateway.services.poller import PymodbusReader, poll_device
from telemetry_gateway.simulator import build_device


def test_client_reads_the_simulator_and_isolates_a_bad_address():
    async def scenario():
        server = ModbusTcpServer(build_device(), address=("127.0.0.1", 0))
        await server.serve_forever(background=True)
        port = server.transport.sockets[0].getsockname()[1]
        device = Device(id=1, name="sim", host="127.0.0.1", port=port, unit_id=1)
        fields = {"register_type": "holding", "word_order": "big", "offset": 0}
        device.tags = [
            Tag(name="level", address=0, data_type="uint16", scale=0.1, **fields),
            Tag(name="pressure", address=4, data_type="float32", scale=1, **fields),
            Tag(name="last", address=99, data_type="uint16", scale=1, **fields),
            Tag(name="missing", address=100, data_type="uint16", scale=1, **fields),
        ]
        reader = PymodbusReader("127.0.0.1", port, timeout=1)
        try:
            return await poll_device(device, reader)
        finally:
            reader.close()
            await server.shutdown()

    result = asyncio.run(scenario())
    values = {tag.name: value for tag, value, _ in result.samples}
    assert 25 <= values["level"] <= 85
    assert 3.5 <= values["pressure"] <= 5
    assert values["last"] == 0
    assert result.errors == {"missing": "modbus exception code 2"}
