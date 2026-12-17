# natpy-test: kind=case expect=run
# summary: constructor-call arguments bind against the constructor the class actually has -- an explicit
#   `__init__` (by keyword and by position), one inherited from a base, a @final class's, a @dataclass's and a
#   @value_type's synthesized field constructor, an Exception subclass's inherited one -- while a class whose
#   hierarchy declares no `__init__` is still constructed with no arguments, directly and as a Callable value
# exercises: 01-type-system/classes-inheritance.md §4a, 01-type-system/dataclasses.md,
#   03-semantics/functions-and-calls.md §10a
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, final

from natpy import value_type
from test_registry import ITestRegistry


class WithInit:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


class InheritsInit(WithInit):
    pass


@final
class SealedWithInit:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


@dataclass
class Fields:
    a: int


class InheritsFields(Fields):
    pass


@value_type
@dataclass(frozen=True)
class Point:
    x: int
    y: int


class NoInit:
    a: int


class NoInitChild(NoInit):
    pass


class Failure(Exception):
    pass


def test_explicit_init_keyword_and_positional() -> None:
    assert WithInit(a=2).a == 2
    assert WithInit(2).a == 2
    assert InheritsInit(a=3).a == 3
    assert InheritsInit(3).a == 3
    assert SealedWithInit(a=4).a + SealedWithInit(4).a == 8


def test_synthesized_constructors() -> None:
    assert Fields(a=5).a == 5
    assert InheritsFields(6).a == 6
    p = Point(x=1, y=2)
    assert p.x + Point(3, 4).y == 5


def test_no_init_takes_no_arguments() -> None:
    n = NoInit()
    n.a = 7
    c = NoInitChild()
    c.a = 8
    make: Callable[[], NoInit] = NoInit
    m = make()
    m.a = 9
    assert n.a + c.a + m.a == 24


def test_exception_subclass_inherits_init() -> None:
    try:
        raise Failure("boom")
    except Failure as e:
        assert str(e) == "boom"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_explicit_init_keyword_and_positional, test_explicit_init_keyword_and_positional.__name__
    )
    registry.add_test_method(test_synthesized_constructors, test_synthesized_constructors.__name__)
    registry.add_test_method(test_no_init_takes_no_arguments, test_no_init_takes_no_arguments.__name__)
    registry.add_test_method(test_exception_subclass_inherits_init, test_exception_subclass_inherits_init.__name__)
