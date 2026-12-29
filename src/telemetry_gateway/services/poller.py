"""Modbus TCP polling: groups contiguous registers into block reads per device."""

import logging
import math
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from telemetry_gateway.db.models import Device, Tag
from telemetry_gateway.logging_config import log_extra
from telemetry_gateway.services.codec import (
    DecodeError,
    decode,
    register_count,
    to_engineering,
)

log = logging.getLogger(__name__)
MAX_BLOCK = 120  # Modbus limit is 125 registers per read

# Modbus exception codes that reject one request rather than report a failed device:
# illegal function, illegal data address, illegal data value.
REQUEST_REJECTED_CODES = frozenset({1, 2, 3})


class RegisterError(Exception):
    """The device answered, but refused to serve the requested registers."""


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


Sample = tuple[Tag, float, datetime]


@dataclass
class PollResult:
    samples: list[Sample] = field(default_factory=list)
    errors: dict[str, str] = field(default_factory=dict)  # tag name -> reason it has no value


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
        from pymodbus.exceptions import ModbusException

        fn = (
            self._client.read_holding_registers
            if register_type == "holding"
            else self._client.read_input_registers
        )
        try:
            rr = await fn(address, count=count, device_id=unit_id)
        except ModbusException as exc:  # not an OSError, e.g. no response in time
            raise ConnectionError(str(exc)) from exc
        if rr.isError():
            code = getattr(rr, "exception_code", None)
            if code in REQUEST_REJECTED_CODES:
                raise RegisterError(f"modbus exception code {code}")
            raise ConnectionError(f"modbus exception: {rr}")
        return list(rr.registers)

    def close(self) -> None:
        self._client.close()


async def poll_device(device: Device, reader: RegisterReader) -> PollResult:
    """Read all tags of a device once.

    Raises ConnectionError on communication failure. A tag that cannot be read or decoded is
    reported in `errors` and does not affect the other tags.
    """
    if not await reader.connect():
        raise ConnectionError(f"cannot connect to {device.host}:{device.port}")
    result = PollResult()
    for block in plan_blocks(list(device.tags)):
        await _poll_block(block, device.unit_id, reader, result)
    log.debug("polled", extra=log_extra(device=device.name, samples=len(result.samples)))
    return result


async def _poll_block(
    block: Block, unit_id: int, reader: RegisterReader, result: PollResult
) -> None:
    try:
        regs = await reader.read(block.register_type, block.start, block.count, unit_id)
    except RegisterError as exc:
        if len(block.tags) == 1:
            result.errors[block.tags[0].name] = str(exc)
            return
        # One bad address fails the whole block, so read its tags one by one.
        for tag in block.tags:
            single = Block(block.register_type, tag.address, register_count(tag.data_type), [tag])
            await _poll_block(single, unit_id, reader, result)
        return
    ts = datetime.now(UTC)
    for tag in block.tags:
        i = tag.address - block.start
        try:
            raw = decode(regs[i : i + register_count(tag.data_type)], tag.data_type, tag.word_order)
        except DecodeError as exc:
            result.errors[tag.name] = str(exc)
            continue
        value = to_engineering(raw, tag.scale, tag.offset)
        if not math.isfinite(value):
            result.errors[tag.name] = f"value is not a finite number: {value}"
            continue
        result.samples.append((tag, without_noise(value), ts))


def without_noise(value: float) -> float:
    """Hide the last digits of a 32-bit float, but keep small values such as a vacuum pressure."""
    return round(value, 6) if abs(value) >= 1 else float(f"{value:.7g}")


def next_backoff(current: float, base: float, maximum: float) -> float:
    return min(maximum, max(base, current * 2))
