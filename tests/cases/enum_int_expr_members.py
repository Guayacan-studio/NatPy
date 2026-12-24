# natpy-test: kind=case expect=run
# summary: an enum member may be an int expression of literals and earlier members of the same class (`RW = R | W`, `ALL = R | W | X`, `HIGH = 1 << 8`), which is how a flag set is written without IntFlag; a repeated value is an alias that iteration skips; `|`, `&` and `^` on IntEnum members give ints
# exercises: 01-type-system/value-vs-reference.md §7

from __future__ import annotations
from enum import Enum, IntEnum, StrEnum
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


class Folded(IntEnum):
    PLUS = +2
    SHIFTED = 64 >> 3
    INVERTED = ~1
    HALF = 7 // 2
    FLOORED = -7 // 2
    REST = -7 % 4


class Speed(IntEnum):
    SLOW = 1
    FAST = 2
    IDLE = 1


class Mode(StrEnum):
    READ = "r"
    WRITE = "w"
    DEFAULT = "r"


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


def test_unary_shift_and_division_fold_as_in_python() -> None:
    assert [int(f) for f in Folded] == [2, 8, -2, 3, -4, 1]


def test_iteration_skips_aliases() -> None:
    assert [s.name for s in Speed] == ["SLOW", "FAST"]
    assert len(Speed) == 2
    assert list(Speed) == [1, 2]
    assert tuple(Speed) == (1, 2)
    assert [int(s) for s in sorted(Speed, reverse=True)] == [2, 1]
    assert [int(s) for s in reversed(Speed)] == [2, 1]
    assert Speed.IDLE.name == "SLOW"
    modes: list[str] = []
    for m in Mode:
        modes.append(m.name)
    assert modes == ["READ", "WRITE"]
    assert Mode.DEFAULT == Mode.READ
    assert len(Speed.__members__) == 3


def level_name(level: Level) -> str:
    return level.name


def test_sorted_by_a_named_key() -> None:
    assert [m.value for m in sorted(Level, key=level_name)] == [1, 10, 15]
    assert [m.name for m in sorted(Level, key=lambda m: m.name, reverse=True)] == ["TOP", "MID", "LOW"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_composite_members_have_folded_values, test_composite_members_have_folded_values.__name__)
    registry.add_test_method(test_flag_operations_on_int_enum_members, test_flag_operations_on_int_enum_members.__name__)
    registry.add_test_method(test_plain_enum_with_computed_values, test_plain_enum_with_computed_values.__name__)
    registry.add_test_method(test_unary_shift_and_division_fold_as_in_python, test_unary_shift_and_division_fold_as_in_python.__name__)
    registry.add_test_method(test_iteration_skips_aliases, test_iteration_skips_aliases.__name__)
    registry.add_test_method(test_sorted_by_a_named_key, test_sorted_by_a_named_key.__name__)
