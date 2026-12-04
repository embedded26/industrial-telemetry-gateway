"""Modbus TCP polling: groups contiguous registers into block reads per device."""

import asyncio
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from telemetry_gateway.db.models import Device, Tag
from telemetry_gateway.logging_config import log_extra
from telemetry_gateway.services.codec import decode, register_count, to_engineering

log = logging.getLogger(__name__)
MAX_BLOCK = 120  # Modbus limit is 125 registers per read


class RegisterReader(Protocol):
    async def connect(self) -> bool: ...
    async def read(
        self, register_type: str, address: int, count: int, unit_id: int
    ) -> list[int]: ...
    def close(self) -> None: ...


@dataclass
class Block:
    register_type: str
    start: int
    count: int
    tags: list[Tag]


def plan_blocks(tags: list[Tag], max_gap: int = 4) -> list[Block]:
    """Merge nearby tag addresses into as few reads as possible."""
    blocks: list[Block] = []
    for rtype in ("holding", "input"):
        items = sorted((t for t in tags if t.register_type == rtype), key=lambda t: t.address)
        current: Block | None = None
        for tag in items:
            end = tag.address + register_count(tag.data_type)
            if (
                current
                and tag.address - (current.start + current.count) <= max_gap
                and end - current.start <= MAX_BLOCK
            ):
                current.count = max(current.count, end - current.start)
                current.tags.append(tag)
            else:
                current = Block(rtype, tag.address, end - tag.address, [tag])
                blocks.append(current)
    return blocks


class PymodbusReader:
    def __init__(self, host: str, port: int, timeout: float) -> None:
        from pymodbus.client import AsyncModbusTcpClient

        self._client = AsyncModbusTcpClient(host, port=port, timeout=timeout, retries=1)

    async def connect(self) -> bool:
        if not self._client.connected:
            await self._client.connect()
        return bool(self._client.connected)

    async def read(self, register_type: str, address: int, count: int, unit_id: int) -> list[int]:
        fn = (
            self._client.read_holding_registers
            if register_type == "holding"
            else self._client.read_input_registers
        )
        rr = await fn(address, count=count, device_id=unit_id)
        if rr.isError():
            raise ConnectionError(f"modbus exception: {rr}")
        return list(rr.registers)

    def close(self) -> None:
        self._client.close()


async def poll_device(device: Device, reader: RegisterReader) -> list[tuple[Tag, float, datetime]]:
    """Read all tags of a device once. Raises ConnectionError on communication failure."""
    if not await reader.connect():
        raise ConnectionError(f"cannot connect to {device.host}:{device.port}")
    samples: list[tuple[Tag, float, datetime]] = []
    for block in plan_blocks(list(device.tags)):
        regs = await reader.read(block.register_type, block.start, block.count, device.unit_id)
        ts = datetime.now(UTC)
        for tag in block.tags:
            i = tag.address - block.start
            raw = decode(regs[i : i + register_count(tag.data_type)], tag.data_type, tag.word_order)
            samples.append((tag, round(to_engineering(raw, tag.scale, tag.offset), 6), ts))
    log.debug("polled", extra=log_extra(device=device.name, samples=len(samples)))
    return samples


def next_backoff(current: float, base: float, maximum: float) -> float:
    return min(maximum, max(base, current * 2))


async def sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)
