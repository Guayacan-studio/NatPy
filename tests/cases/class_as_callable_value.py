# natpy-test: kind=case expect=run
# summary: a class used as a `Callable[..., C]` value constructs an instance with the callable's arguments, as in
#   mypy -- an annotated local, a ternary arm stored into a field, a call argument (plain and nullable slot, and
#   through a generic `map`), a `return`, a rebinding of an already-declared local, a two-field dataclass, a
#   @value_type, and a subclass where the slot returns its base
# exercises: 03-semantics/functions-and-calls.md
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from natpy import value_type
from test_registry import ITestRegistry


class C:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Sub(C):
    def __init__(self, n: int) -> None:
        super().__init__(n * 10)


@dataclass
class Pair:
    a: int
    b: str


@value_type
@dataclass(frozen=True)
class Point:
    x: float = 0.0
    y: float = 0.0


class D:
    f: Callable[[int], C]

    def __init__(self, g: Callable[[int], C] | None = None) -> None:
        self.f = C if g is None else g


def apply(make: Callable[[int], C], n: int) -> int:
    return make(n).n


def apply_opt(make: Callable[[int], C] | None, n: int) -> int:
    if make is None:
        return -1
    return make(n).n


def factory() -> Callable[[int], C]:
    return Sub


def test_annotated_local_and_field() -> None:
    a: Callable[[int], C] = C
    assert a(1).n == 1
    assert D().f(2).n == 2
    assert D(Sub).f(3).n == 30
    b: Callable[[int], C] = Sub
    b = C
    assert b(4).n == 4


def test_argument_and_return() -> None:
    assert apply(C, 5) == 5
    assert apply(Sub, 5) == 50
    assert apply_opt(C, 6) == 6
    assert apply_opt(None, 6) == -1
    assert [c.n for c in map(C, [1, 2])] == [1, 2]
    assert factory()(7).n == 70


def test_dataclass_and_value_type() -> None:
    mk: Callable[[int, str], Pair] = Pair
    p = mk(1, "x")
    assert p.a == 1 and p.b == "x"
    mkp: Callable[[float, float], Point] = Point
    assert mkp(1.5, 2.0).y == 2.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_annotated_local_and_field, test_annotated_local_and_field.__name__)
    registry.add_test_method(test_argument_and_return, test_argument_and_return.__name__)
    registry.add_test_method(test_dataclass_and_value_type, test_dataclass_and_value_type.__name__)
