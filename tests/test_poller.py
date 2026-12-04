import asyncio

import pytest

from telemetry_gateway.db.models import Device, Tag
from telemetry_gateway.services.codec import encode
from telemetry_gateway.services.poller import next_backoff, plan_blocks, poll_device


def make_tags():
    return [
        Tag(
            id=1,
            name="a",
            register_type="holding",
            address=0,
            data_type="uint16",
            word_order="big",
            scale=0.1,
            offset=0,
        ),
        Tag(
            id=2,
            name="b",
            register_type="holding",
            address=4,
            data_type="float32",
            word_order="big",
            scale=1,
            offset=0,
        ),
        Tag(
            id=3,
            name="c",
            register_type="holding",
            address=200,
            data_type="int16",
            word_order="big",
            scale=1,
            offset=0,
        ),
        Tag(
            id=4,
            name="d",
            register_type="input",
            address=0,
            data_type="uint16",
            word_order="big",
            scale=1,
            offset=0,
        ),
    ]


def test_plan_blocks_merges_close_addresses():
    blocks = plan_blocks(make_tags())
    holding = [b for b in blocks if b.register_type == "holding"]
    assert [(b.start, b.count) for b in holding] == [(0, 6), (200, 1)]
    assert len([b for b in blocks if b.register_type == "input"]) == 1


class FakeReader:
    def __init__(self, memory, fail=False):
        self.memory = memory
        self.fail = fail
        self.reads = 0

    async def connect(self):
        return not self.fail

    async def read(self, register_type, address, count, unit_id):
        self.reads += 1
        return [self.memory[register_type].get(address + i, 0) for i in range(count)]

    def close(self):
        pass


def test_poll_device_decodes_values():
    device = Device(id=1, name="plc", host="x", port=502, unit_id=1)
    device.tags = make_tags()
    mem = {"holding": {0: 625, 200: encode(-5, "int16")[0]}, "input": {0: 7}}
    for i, r in enumerate(encode(4.5, "float32")):
        mem["holding"][4 + i] = r
    reader = FakeReader(mem)
    samples = asyncio.run(poll_device(device, reader))
    values = {tag.name: v for tag, v, _ in samples}
    assert values == {"a": pytest.approx(62.5), "b": pytest.approx(4.5), "c": -5, "d": 7}
    assert reader.reads == 3


def test_poll_device_connection_error():
    device = Device(id=1, name="plc", host="x", port=502, unit_id=1)
    device.tags = make_tags()
    with pytest.raises(ConnectionError):
        asyncio.run(poll_device(device, FakeReader({}, fail=True)))


def test_backoff_doubles_and_caps():
    assert next_backoff(0, 2, 30) == 2
    assert next_backoff(2, 2, 30) == 4
    assert next_backoff(20, 2, 30) == 30
