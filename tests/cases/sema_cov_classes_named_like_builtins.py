# natpy-test: kind=case expect=run
# summary: Classes and variables of a module that take the names of builtins, of typing's forms and of enum's classes
# exercises: 03-semantics/modules.md, 01-type-system/runtime-type-info.md
from __future__ import annotations

import enum
import typing

from test_registry import ITestRegistry

ValueError: str = "not an error"


class list:
    n: int = 1


class More(list):
    pass


class set:
    n: int = 2


class Callable:
    n: int = 3


class Enum:
    n: int = 4


class Optional:
    n: int = 5


def is_own(x: list, c: More, s: set, f: Callable) -> str:
    return f"{isinstance(x, list)} {isinstance(c, list)} {isinstance(s, frozenset)} {isinstance(f, Callable)}"


def no_member(e: enum.Enum | None) -> bool:
    return e is None


def or_zero(n: typing.Optional[int]) -> int:
    return n or 0


def test_names_of_the_module_come_first() -> None:
    assert is_own(list(), More(), set(), Callable()) == "True True False True"
    assert ValueError == "not an error" and f"{ValueError}" == "not an error"
    o: object = list()
    assert isinstance(o, list) and not isinstance(o, (int, set)) and not isinstance(More(), set)
    d = {"a": 1}
    assert d.keys() != set()
    assert no_member(None) and Enum().n == 4 and or_zero(None) + or_zero(2) == 2 and Optional().n == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_names_of_the_module_come_first, test_names_of_the_module_come_first.__name__)
