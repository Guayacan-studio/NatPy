# natpy-test: kind=case expect=run
# summary: int.to_bytes / int.from_bytes / bit_length / bit_count at the 64-bit boundary -- INT64_MIN and INT64_MAX round trips at every width from 8 to 16, length-0 and leading-zero forms, and the exact OverflowError/ValueError texts
# exercises: 05-stdlib/builtins.md, 02-runtime-library/strings.md

from __future__ import annotations

from typing import Callable

from test_registry import ITestRegistry

INT64_MAX: int = 9223372036854775807
INT64_MIN: int = -9223372036854775807 - 1


def outcome(f: Callable[[], object]) -> str:
    try:
        f()
    except Exception as e:
        return type(e).__name__ + ": " + str(e)
    return "no error"


def test_round_trip_at_every_width() -> None:
    for width in range(8, 17):
        for order in ("big", "little"):
            top = INT64_MAX.to_bytes(width, order, signed=True)
            assert len(top) == width
            assert int.from_bytes(top, order, signed=True) == INT64_MAX
            bottom = INT64_MIN.to_bytes(width, order, signed=True)
            assert len(bottom) == width
            assert int.from_bytes(bottom, order, signed=True) == INT64_MIN
            minus_one = (-1).to_bytes(width, order, signed=True)
            assert minus_one == b"\xff" * width
            assert int.from_bytes(minus_one, order, signed=True) == -1
            zero = (0).to_bytes(width, order)
            assert zero == bytes(width) and int.from_bytes(zero, order) == 0
    assert INT64_MIN.to_bytes(8, "big", signed=True) == b"\x80\x00\x00\x00\x00\x00\x00\x00"
    assert INT64_MIN.to_bytes(8, "little", signed=True) == b"\x00\x00\x00\x00\x00\x00\x00\x80"
    assert INT64_MAX.to_bytes(8, "big") == b"\x7f\xff\xff\xff\xff\xff\xff\xff"
    assert INT64_MIN.to_bytes(16, "big", signed=True) == b"\xff" * 8 + b"\x80" + bytes(7)
    assert INT64_MAX.to_bytes(9, "little") == b"\xff\xff\xff\xff\xff\xff\xff\x7f\x00"


def test_unsigned_and_short_widths() -> None:
    assert int.from_bytes(b"\x7f" + b"\xff" * 7, "big") == INT64_MAX
    assert int.from_bytes(b"\xff" * 8, "big", signed=True) == -1
    assert int.from_bytes(bytes(8) + b"\x01", "big") == 1
    assert int.from_bytes(b"\x01" + bytes(8), "little") == 1
    assert (0).to_bytes(0, "big") == b"" and int.from_bytes(b"", "big") == 0
    assert (255).to_bytes(1, "big") == b"\xff" and (-128).to_bytes(1, "big", signed=True) == b"\x80"
    assert (127).to_bytes(1, "little", signed=True) == b"\x7f"
    assert int.from_bytes(b"\x80", "big", signed=True) == -128
    assert int.from_bytes(b"\x80", "big") == 128


def test_overflow_and_value_errors() -> None:
    assert outcome(lambda: (256).to_bytes(1, "big")) == "OverflowError: int too big to convert"
    assert outcome(lambda: (128).to_bytes(1, "big", signed=True)) == "OverflowError: int too big to convert"
    assert outcome(lambda: (-129).to_bytes(1, "big", signed=True)) == "OverflowError: int too big to convert"
    assert outcome(lambda: (1).to_bytes(0, "big")) == "OverflowError: int too big to convert"
    assert outcome(lambda: (-1).to_bytes(8, "big")) == "OverflowError: can't convert negative int to unsigned"
    assert outcome(lambda: INT64_MIN.to_bytes(7, "big", signed=True)) == "OverflowError: int too big to convert"
    assert outcome(lambda: (1).to_bytes(4, "middle")) == "ValueError: byteorder must be either 'little' or 'big'"
    assert outcome(lambda: int.from_bytes(b"\x01", "middle")) == "ValueError: byteorder must be either 'little' or 'big'"
    assert outcome(lambda: (1).to_bytes(-1, "big")) == "ValueError: length argument must be non-negative"


def test_bit_length_and_count_at_limits() -> None:
    assert INT64_MIN.bit_length() == 64 and INT64_MAX.bit_length() == 63
    assert INT64_MIN.bit_count() == 1 and INT64_MAX.bit_count() == 63
    assert (-1).bit_length() == 1 and (0).bit_length() == 0 and (0).bit_count() == 0
    assert (-255).bit_length() == 8 and (-255).bit_count() == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_round_trip_at_every_width, test_round_trip_at_every_width.__name__)
    registry.add_test_method(test_unsigned_and_short_widths, test_unsigned_and_short_widths.__name__)
    registry.add_test_method(test_overflow_and_value_errors, test_overflow_and_value_errors.__name__)
    registry.add_test_method(test_bit_length_and_count_at_limits, test_bit_length_and_count_at_limits.__name__)
