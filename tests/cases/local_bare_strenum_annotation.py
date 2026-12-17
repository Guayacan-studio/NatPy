# natpy-test: kind=case expect=run
# summary: a local variable annotated with the bare StrEnum/IntEnum base as a generic argument erases like a
#   parameter does, so it can be passed to a parameter of the same spelling
# exercises: value-vs-reference.md §7

from __future__ import annotations
from enum import IntEnum
from enum import StrEnum
from typing import Mapping
from test_registry import ITestRegistry


class Key(StrEnum):
    ROW = "grid.row"


class Rank(IntEnum):
    FIRST = 1


def count_str_keyed(m: Mapping[StrEnum, object]) -> int:
    return len(m)


def count_int_keyed(m: dict[IntEnum, bool]) -> int:
    return len(m)


def test_local_dict_with_bare_strenum_key() -> None:
    seed: dict[StrEnum, object] = {Key.ROW: "x"}
    assert count_str_keyed(seed) == 1


def test_local_dict_with_bare_intenum_key() -> None:
    seed: dict[IntEnum, bool] = {Rank.FIRST: True}
    assert count_int_keyed(seed) == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_local_dict_with_bare_strenum_key, test_local_dict_with_bare_strenum_key.__name__)
    registry.add_test_method(test_local_dict_with_bare_intenum_key, test_local_dict_with_bare_intenum_key.__name__)
