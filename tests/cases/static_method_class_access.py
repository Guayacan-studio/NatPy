# natpy-test: kind=case expect=run
# summary: @staticmethod/@classmethod reached through the class itself -- called and read as a
#   Callable value -- via a bare class name, a parametrized generic class (Box[int]), a type[C]
#   local and a @value_type class; includes an overloaded (union-param) static method selected by the
#   target Callable's signature, a refcount-borrowable reference parameter, a nullable Callable target
#   and a static method passed as sorted()'s key
# exercises: 01-type-system/classes-inheritance.md, 03-semantics/functions-and-calls.md §11
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from natpy import value_type
from test_registry import ITestRegistry


class Util:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    @staticmethod
    def double(x: int) -> int:
        return x * 2

    @staticmethod
    def show(v: int | str) -> str:
        return "v=" + str(v)

    @staticmethod
    def label(u: Util) -> str:
        return "u" + str(u.base)

    @classmethod
    def make(cls, b: int) -> Util:
        return Util(b)


class Box[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    @staticmethod
    def wrap(x: T) -> Box[T]:
        return Box[T](x)


@value_type
@dataclass(frozen=True)
class P:
    x: int = 0

    @staticmethod
    def shifted(k: int) -> int:
        return k + 100


def apply(f: Callable[[int], int], x: int) -> int:
    return f(x)


def maybe(f: Callable[[int], int] | None, x: int) -> int:
    return f(x) if f is not None else -1


def test_calls_through_class() -> None:
    assert Util.double(3) == 6
    assert Util.show(1) == "v=1"
    assert Util.show("a") == "v=a"
    assert Util.make(4).base == 4
    assert Box[int].wrap(5).item == 5
    assert P.shifted(2) == 102
    t: type[Util] = Util
    assert t.double(1) + t.make(2).base == 4


def test_values_through_class() -> None:
    f: Callable[[int], int] = Util.double
    assert f(5) == 10
    assert apply(Util.double, 7) == 14
    g: Callable[[str], str] = Util.show
    assert g("z") == "v=z"
    gi: Callable[[int], str] = Util.show
    assert gi(3) == "v=3"
    h: Callable[[int], Util] = Util.make
    assert h(9).base == 9
    lab: Callable[[Util], str] = Util.label
    assert lab(Util(2)) == "u2"
    assert sorted([Util(3), Util(1)], key=Util.label)[0].base == 1
    opt: Callable[[int], int] | None = Util.double
    assert maybe(opt, 4) == 8
    assert maybe(Util.double, 6) == 12
    w: Callable[[int], Box[int]] = Box[int].wrap
    assert w(3).item == 3
    ps: Callable[[int], int] = P.shifted
    assert ps(1) == 101
    t: type[Util] = Util
    td: Callable[[int], int] = t.double
    assert td(4) == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_calls_through_class, test_calls_through_class.__name__)
    registry.add_test_method(test_values_through_class, test_values_through_class.__name__)
