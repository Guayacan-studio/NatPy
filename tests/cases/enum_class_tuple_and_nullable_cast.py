# natpy-test: kind=case expect=run
# summary: `tuple(SomeEnum)` is a tuple of every member, typed with one slot per member; `cast(C | None, x)`
#   downcasts a reference and keeps None as None.
# exercises: docs/01-type-system/value-vs-reference.md §7 (iterating an enum class), docs/01-type-system/nullability.md

from __future__ import annotations

from enum import Enum
from enum import IntEnum
from typing import cast

from test_registry import ITestRegistry


class enum_tuple_cast__Color(Enum):
    RED = "red"
    GREEN = "green"


class enum_tuple_cast__Level(IntEnum):
    LOW = 1
    HIGH = 2
    TOP = 3


class enum_tuple_cast__Base:
    pass


class enum_tuple_cast__Derived(enum_tuple_cast__Base):
    pass


def enum_tuple_cast__as_derived(b: enum_tuple_cast__Base | None) -> enum_tuple_cast__Derived | None:
    return cast(enum_tuple_cast__Derived | None, b)


def test_tuple_of_plain_enum() -> None:
    colors = tuple(enum_tuple_cast__Color)
    assert len(colors) == 2
    assert colors[0] == enum_tuple_cast__Color.RED
    assert colors[1] == enum_tuple_cast__Color.GREEN


def test_tuple_of_int_enum() -> None:
    levels = tuple(enum_tuple_cast__Level)
    assert len(levels) == 3
    assert levels[2] == enum_tuple_cast__Level.TOP
    assert sum(int(level) for level in levels) == 6


def test_nullable_cast_downcasts_and_keeps_none() -> None:
    d = enum_tuple_cast__Derived()
    assert enum_tuple_cast__as_derived(d) is d
    assert enum_tuple_cast__as_derived(None) is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_of_plain_enum, test_tuple_of_plain_enum.__name__)
    registry.add_test_method(test_tuple_of_int_enum, test_tuple_of_int_enum.__name__)
    registry.add_test_method(
        test_nullable_cast_downcasts_and_keeps_none, test_nullable_cast_downcasts_and_keeps_none.__name__
    )
