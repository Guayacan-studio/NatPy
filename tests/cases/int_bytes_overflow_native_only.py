# natpy-test: kind=native-only expect=run
# summary: deliberate NatPy/CPython divergence -- int is a 64-bit integer, so int.from_bytes of a value outside the
#   int64 range raises OverflowError where CPython returns an arbitrary-precision int
# exercises: 05-stdlib/builtins.md, 01-type-system/value-vs-reference.md

from __future__ import annotations


def overflow_text(data: bytes, order: str, signed: bool) -> str:
    try:
        int.from_bytes(data, order, signed=signed)
    except OverflowError as e:
        return str(e)
    return "no error"


def test_from_bytes_beyond_int64() -> None:
    assert overflow_text(b"\xff" * 8, "big", False) == "int too big to convert"
    assert overflow_text(b"\x80" + bytes(7), "big", False) == "int too big to convert"
    assert overflow_text(b"\x01" + bytes(8), "big", False) == "int too big to convert"
    assert overflow_text(bytes(8) + b"\x01" + bytes(8), "little", False) == "int too big to convert"
    assert overflow_text(b"\x7f" + b"\xff" * 8, "big", True) == "int too big to convert"
    assert overflow_text(b"\x80" + bytes(8), "big", True) == "int too big to convert"
    assert overflow_text(b"\x7f" + b"\xff" * 7, "big", False) == "no error"
    assert overflow_text(b"\x80" + bytes(7), "big", True) == "no error"


def __main__() -> int:
    test_from_bytes_beyond_int64()
    return 0
