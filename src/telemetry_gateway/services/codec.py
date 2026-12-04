"""Decode raw 16-bit Modbus registers into engineering values.

Supported data types follow common PLC conventions:
  uint16, int16 (1 register), uint32, int32, float32 (2 registers).
Word order "big" means the high word is at the lower address (Modbus default);
"little" swaps the two words (common on some vendors' devices).
"""

import struct

REGISTER_COUNT = {"uint16": 1, "int16": 1, "uint32": 2, "int32": 2, "float32": 2}
SUPPORTED_TYPES = tuple(REGISTER_COUNT)


class DecodeError(ValueError):
    pass


def register_count(data_type: str) -> int:
    try:
        return REGISTER_COUNT[data_type]
    except KeyError as exc:
        raise DecodeError(f"unsupported data type: {data_type}") from exc


def decode(registers: list[int], data_type: str, word_order: str = "big") -> float:
    count = register_count(data_type)
    if len(registers) != count:
        raise DecodeError(f"{data_type} needs {count} registers, got {len(registers)}")
    if any(not 0 <= r <= 0xFFFF for r in registers):
        raise DecodeError("register value out of 16-bit range")
    regs = list(registers)
    if count == 2 and word_order == "little":
        regs.reverse()
    raw = b"".join(r.to_bytes(2, "big") for r in regs)
    fmt = {"uint16": ">H", "int16": ">h", "uint32": ">I", "int32": ">i", "float32": ">f"}[data_type]
    return float(struct.unpack(fmt, raw)[0])


def encode(value: float, data_type: str, word_order: str = "big") -> list[int]:
    """Inverse of decode; used by the simulator and tests."""
    fmt = {"uint16": ">H", "int16": ">h", "uint32": ">I", "int32": ">i", "float32": ">f"}[data_type]
    raw = struct.pack(fmt, value if data_type == "float32" else int(value))
    regs = [int.from_bytes(raw[i : i + 2], "big") for i in range(0, len(raw), 2)]
    if len(regs) == 2 and word_order == "little":
        regs.reverse()
    return regs


def to_engineering(raw: float, scale: float, offset: float) -> float:
    return raw * scale + offset
