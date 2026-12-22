# natpy-test: kind=case expect=run
# summary: the decorators and `field` the compiler gives a meaning are resolved through the imports -- module-qualified,
#   aliased and `functools.cache` spellings mean the same as the bare name -- and a user's own `field` stays an
#   ordinary function
# exercises: 03-semantics/function-decorators.md §2, 01-type-system/dataclasses.md §6

from __future__ import annotations
import abc
import dataclasses
import dataclasses as dc
import enum
import functools as ft
import typing
from abc import ABC
from abc import abstractmethod as must_override
from dataclasses import dataclass as record
from dataclasses import field as record_field
from enum import IntEnum
from functools import cache as memo
from natpy import value_type as flat
from typing import Callable
from typing import final as sealed
from test_registry import ITestRegistry


@dataclasses.dataclass
class Qualified:
    x: int
    items: list[int] = dataclasses.field(default_factory=list)


@dc.dataclass(frozen=True, order=True)
class ThroughAlias:
    x: int
    note: str = dc.field(default="n", compare=False)


@record
class Renamed:
    x: int
    items: list[int] = record_field(default_factory=lambda: [7])


@flat
@record(frozen=True)
class Flat:
    x: int = 0


def field(default: int) -> int:
    return default * 2


@record
class OwnField:
    x: int = field(default=3)


class Shape(ABC):
    @abc.abstractmethod
    def sides(self) -> int: ...

    @must_override
    def name(self) -> str: ...


@typing.final
class Square(Shape):
    def sides(self) -> int:
        return 4

    @sealed
    def name(self) -> str:
        return "square"


@enum.unique
class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Calls:
    count: int = 0


CALLS: Calls = Calls()


@memo
def cached(x: int) -> int:
    CALLS.count += 1
    return x * 2


@ft.lru_cache(maxsize=4)
def bounded(x: int) -> int:
    CALLS.count += 1
    return x * 3


@typing.overload
def widen(x: int) -> int: ...
@typing.overload
def widen(x: str) -> str: ...
def widen(x: int | str) -> int | str:
    return x


def logged[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @ft.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        CALLS.count += 1
        return func(*args, **kwargs)
    return wrapper


@logged
def triple(x: int) -> int:
    return 3 * x


@sealed
class Node:
    _kind: int = 1

    @property
    def abc(self) -> int:
        """Called like an imported module."""
        return self._kind

    @abc.setter
    def abc(self, value: int) -> None:
        self._kind = value


def test_qualified_wraps() -> None:
    CALLS.count = 0
    assert triple(2) == 6 and CALLS.count == 1


def test_property_named_like_a_module() -> None:
    node = Node()
    node.abc = 4
    assert node.abc == 4


def test_dataclass_spellings() -> None:
    assert Qualified(1) == Qualified(1)
    a = Qualified(1)
    a.items.append(5)
    assert Qualified(1).items == []
    assert ThroughAlias(1, "a") == ThroughAlias(1, "b")
    assert ThroughAlias(1) < ThroughAlias(2)
    assert Renamed(1).items == [7]
    assert Flat(2) == Flat(2)


def test_own_field_function() -> None:
    assert OwnField().x == 6


def test_class_and_method_markers() -> None:
    shape: Shape = Square()
    assert shape.sides() == 4
    assert shape.name() == "square"
    assert Level.HIGH == 2


def test_function_markers() -> None:
    CALLS.count = 0
    assert cached(2) + cached(2) == 8
    assert bounded(2) + bounded(2) == 12
    assert CALLS.count == 2
    assert widen(1) == 1
    assert widen("a") == "a"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dataclass_spellings, test_dataclass_spellings.__name__)
    registry.add_test_method(test_own_field_function, test_own_field_function.__name__)
    registry.add_test_method(test_class_and_method_markers, test_class_and_method_markers.__name__)
    registry.add_test_method(test_function_markers, test_function_markers.__name__)
    registry.add_test_method(test_qualified_wraps, test_qualified_wraps.__name__)
    registry.add_test_method(test_property_named_like_a_module, test_property_named_like_a_module.__name__)
