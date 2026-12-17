# natpy-test: kind=case expect=run
# summary: int.to_bytes / from_bytes / bit_length / bit_count call forms -- keyword arguments, defaults, from_bytes over a generator/list/bytearray, narrowed and nullable int receivers, bool and IntEnum receivers, and the int.to_bytes(x, ...) class-call spelling
# exercises: 05-stdlib/builtins.md, 01-type-system/value-vs-reference.md §7

from __future__ import annotations

from enum import IntEnum
from typing import Iterator

from test_registry import ITestRegistry


class Level(IntEnum):
    LOW = 5
    HIGH = 300


class Holder:
    count: int | None

    def __init__(self, count: int | None) -> None:
        self.count = count


def evens() -> Iterator[int]:
    yield 1
    yield 2


def width_of(x: int | None) -> int:
    if x is None:
        return -1
    return x.bit_length()


def test_keyword_and_default_forms() -> None:
    assert (258).to_bytes(length=2, byteorder="big") == b"\x01\x02"
    assert (258).to_bytes(2, byteorder="little") == b"\x02\x01"
    assert (-2).to_bytes(2, "big", signed=True) == b"\xff\xfe"
    assert (-2).to_bytes(length=2, byteorder="little", signed=True) == b"\xfe\xff"
    assert (5).to_bytes() == b"\x05"
    assert (5).to_bytes(3) == b"\x00\x00\x05"
    assert int.from_bytes(b"\x01\x02", byteorder="little") == 0x0201
    assert int.from_bytes(b"\xff\xfe", "big", signed=True) == -2
    assert int.from_bytes(b"\xff", signed=True) == -1
    assert int.from_bytes(b"\x01\x00") == 256
    assert int.to_bytes(300, 2, "big") == b"\x01\x2c"


def test_from_bytes_over_iterables() -> None:
    assert int.from_bytes((i for i in range(3)), "big") == 258
    assert int.from_bytes(evens(), "big") == 258
    assert int.from_bytes([1, 2], "little") == 513
    assert int.from_bytes(bytearray(b"\x01\x01"), "big") == 257
    assert int.from_bytes(range(1, 3), "big") == 258
    assert int.from_bytes(bytes([0, 7]), "big") == 7


def test_narrowed_and_nullable_receivers() -> None:
    assert width_of(None) == -1 and width_of(8) == 4
    opt: int | None = 5
    if opt is not None:
        assert opt.to_bytes(2, "big") == b"\x00\x05"
        assert opt.bit_count() == 2
    holder = Holder(255)
    if holder.count is not None:
        assert holder.count.bit_length() == 8
        assert holder.count.to_bytes(1, "big") == b"\xff"
    assert (width_of(3) + 1).bit_length() == 2
    assert len((1 << 20).to_bytes(4, "big")) == 4


def test_bool_and_int_enum_receivers() -> None:
    assert True.bit_length() == 1 and False.bit_length() == 0
    assert True.bit_count() == 1
    assert True.to_bytes(1, "big") == b"\x01"
    flag: bool = False
    assert flag.to_bytes(2, "big") == b"\x00\x00"
    assert Level.LOW.bit_length() == 3 and Level.HIGH.bit_length() == 9
    assert Level.LOW.to_bytes(1, "big") == b"\x05"
    assert Level.HIGH.bit_count() == 4
    assert int.from_bytes(Level.HIGH.to_bytes(2, "big"), "big") == 300


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_keyword_and_default_forms, test_keyword_and_default_forms.__name__)
    registry.add_test_method(test_from_bytes_over_iterables, test_from_bytes_over_iterables.__name__)
    registry.add_test_method(test_narrowed_and_nullable_receivers, test_narrowed_and_nullable_receivers.__name__)
    registry.add_test_method(test_bool_and_int_enum_receivers, test_bool_and_int_enum_receivers.__name__)
