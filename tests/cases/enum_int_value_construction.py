# natpy-test: kind=case expect=run
# summary: an int-valued Enum is constructed from a member's value (`Color(2)`, ValueError for one no member carries) and its members compare by identity (`is`) as the singletons they are in CPython
# exercises: value-vs-reference.md §7

from __future__ import annotations

from enum import Enum

from test_registry import ITestRegistry


class EvColor(Enum):
    RED = 1
    GREEN = 2
    BLUE = 3


def ev_from(v: int) -> str:
    try:
        return EvColor(v).name
    except ValueError:
        return "invalid"


def test_enum_int_value_construction() -> None:
    assert EvColor(2) is EvColor.GREEN and EvColor(1) is not EvColor.GREEN
    assert EvColor(2).name == "GREEN" and EvColor(3) is EvColor.BLUE
    assert ev_from(1) == "RED" and ev_from(7) == "invalid"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_int_value_construction, test_enum_int_value_construction.__name__)
