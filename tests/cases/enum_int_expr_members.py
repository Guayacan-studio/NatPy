# natpy-test: kind=case expect=run
# summary: an enum member may be an int expression of literals and earlier members of the same class (`RW = R | W`, `ALL = R | W | X`, `HIGH = 1 << 8`), which is how a flag set is written without IntFlag; `|`, `&` and `^` on IntEnum members give ints
# exercises: 01-type-system/value-vs-reference.md §7

from __future__ import annotations
from enum import Enum, IntEnum
from test_registry import ITestRegistry


class Perm(IntEnum):
    NONE = 0
    R = 1
    W = 2
    X = 4
    RW = R | W
    ALL = R | W | X
    HIGH = 1 << 8
    MASK = ALL ^ W
    NEG = -(1 << 3)
    SUM = R + W * 4 - 1


class Level(Enum):
    LOW = 1
    MID = LOW * 10
    TOP = MID + 5


def has(value: int, flag: Perm) -> bool:
    return (value & flag) != 0


def test_composite_members_have_folded_values() -> None:
    assert Perm.RW == 3
    assert Perm.ALL == 7
    assert Perm.HIGH == 256
    assert Perm.MASK == 5
    assert Perm.NEG == -8
    assert Perm.SUM == 8
    assert int(Perm.RW) == 3
    assert Perm.RW.value == 3


def test_flag_operations_on_int_enum_members() -> None:
    granted = Perm.R | Perm.X
    assert granted == 5
    assert has(granted, Perm.R)
    assert not has(granted, Perm.W)
    assert has(Perm.ALL, Perm.W)
    assert (Perm.ALL & ~Perm.W) == 5
    assert (granted ^ Perm.R) == 4
    assert Perm(3) == Perm.RW


def test_plain_enum_with_computed_values() -> None:
    assert Level.MID.value == 10
    assert Level.TOP.value == 15
    assert Level.LOW.name == "LOW"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_composite_members_have_folded_values, test_composite_members_have_folded_values.__name__)
    registry.add_test_method(test_flag_operations_on_int_enum_members, test_flag_operations_on_int_enum_members.__name__)
    registry.add_test_method(test_plain_enum_with_computed_values, test_plain_enum_with_computed_values.__name__)
