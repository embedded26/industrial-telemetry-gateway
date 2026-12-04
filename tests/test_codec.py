import pytest

from telemetry_gateway.services.codec import DecodeError, decode, encode, to_engineering


@pytest.mark.parametrize(
    "value,dtype",
    [
        (0, "uint16"),
        (65535, "uint16"),
        (-1, "int16"),
        (-32768, "int16"),
        (4_000_000_000, "uint32"),
        (-123456, "int32"),
    ],
)
def test_integer_roundtrip(value, dtype):
    assert decode(encode(value, dtype), dtype) == value


@pytest.mark.parametrize("order", ["big", "little"])
def test_float_roundtrip_word_order(order):
    regs = encode(4.25, "float32", order)
    assert decode(regs, "float32", order) == pytest.approx(4.25)


def test_word_order_matters():
    regs = encode(123456, "uint32", "big")
    assert decode(regs, "uint32", "little") != 123456


def test_int16_negative_from_raw_register():
    assert decode([0xFFFE], "int16") == -2


def test_wrong_register_count():
    with pytest.raises(DecodeError):
        decode([1], "float32")


def test_out_of_range_register():
    with pytest.raises(DecodeError):
        decode([70000], "uint16")


def test_unsupported_type():
    with pytest.raises(DecodeError):
        decode([1], "bool")


def test_scaling():
    assert to_engineering(625, 0.1, -10) == pytest.approx(52.5)
