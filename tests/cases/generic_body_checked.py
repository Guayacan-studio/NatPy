# natpy-test: kind=case expect=run
# summary: what a generic body may do with its own type parameters -- a bound's members and
#   operators, a constraint set's per-arm operators, and the object-level operations every
#   unbounded `T` still has
# exercises: 01-type-system/generics.md §3 and §6

from __future__ import annotations
from abc import abstractmethod
from dataclasses import dataclass
from natpy import value_type
from typing import Protocol
from test_registry import ITestRegistry


class gbc__Shape:
    scale: float

    def __init__(self, scale: float) -> None:
        self.scale = scale

    def area(self) -> float:
        return self.scale * self.scale

    def name(self) -> str:
        return "shape"


class gbc__Square(gbc__Shape):
    def __init__(self, scale: float) -> None:
        super().__init__(scale)

    def name(self) -> str:
        return "square"


@value_type
@dataclass(frozen=True)
class gbc__Vec2:
    x: float
    y: float

    def __add__(self, other: gbc__Vec2) -> gbc__Vec2:
        return gbc__Vec2(self.x + other.x, self.y + other.y)

    def __mul__(self, factor: float) -> gbc__Vec2:
        return gbc__Vec2(self.x * factor, self.y * factor)


# A bound gives the body every member the bound declares, dispatched virtually.
class gbc__Group[T: gbc__Shape]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    def total_area(self) -> float:
        acc = 0.0
        for s in self.items:
            acc = acc + s.area()
        return acc

    def first_name(self) -> str:
        return self.items[0].name()

    def first_scale(self) -> float:
        return self.items[0].scale


def gbc__wider[T: gbc__Shape](a: T, b: T) -> T:
    if a.area() > b.area():
        return a
    return b


# A constraint set gives the body whatever EVERY arm provides -- `float` brings its own
# operators, `gbc__Vec2` its declared `__add__`/`__mul__`.
def gbc__lerp[T: (float, gbc__Vec2)](a: T, b: T, t: float) -> T:
    return a + (b + a * -1.0) * t


# A Protocol bound is satisfied structurally: a primitive, a @value_type struct and a
# reference class all satisfy `gbc__Sortable` without inheriting anything.
class gbc__Sortable(Protocol):
    @abstractmethod
    def __lt__(self, other: object) -> bool: ...


@value_type
@dataclass(frozen=True)
class gbc__Money:
    cents: int

    def __lt__(self, other: gbc__Money) -> bool:
        return self.cents < other.cents


class gbc__Ranked:
    rank: int

    def __init__(self, rank: int) -> None:
        self.rank = rank

    def __lt__(self, other: gbc__Ranked) -> bool:
        return self.rank < other.rank


class gbc__Bag[T: gbc__Sortable]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    def smallest(self) -> T:
        best = self.items[0]
        for x in self.items:
            if x < best:
                best = x
        return best


def gbc__smaller[T: gbc__Sortable](a: T, b: T) -> T:
    if a < b:
        return a
    return b


# An unbounded `T` is checked the way `object` is: identity, equality, str/repr, and storing
# it in containers of `T`.
def gbc__count_equal[T](items: list[T], probe: T) -> int:
    n = 0
    for x in items:
        if x == probe:
            n = n + 1
    return n


def gbc__describe[T](x: T) -> str:
    if x is None:
        return "none"
    return str(x)


def gbc__pair[T](a: T, b: T) -> list[T]:
    out: list[T] = []
    out.append(a)
    out.append(b)
    return out


def test_gbc_bound_members() -> None:
    g = gbc__Group[gbc__Square]([gbc__Square(2.0), gbc__Square(3.0)])
    assert g.total_area() == 13.0
    assert g.first_name() == "square"
    assert g.first_scale() == 2.0
    base = gbc__Group[gbc__Shape]([gbc__Shape(1.0)])
    assert base.first_name() == "shape"
    assert gbc__wider(gbc__Square(1.0), gbc__Square(4.0)).area() == 16.0


def test_gbc_constraint_set_operators() -> None:
    assert gbc__lerp(0.0, 10.0, 0.5) == 5.0
    mid = gbc__lerp(gbc__Vec2(0.0, 0.0), gbc__Vec2(4.0, 8.0), 0.5)
    assert mid.x == 2.0
    assert mid.y == 4.0


def test_gbc_unbounded_object_level() -> None:
    assert gbc__count_equal([1, 2, 2, 3], 2) == 2
    assert gbc__count_equal(["a", "b"], "b") == 1
    assert gbc__describe(7) == "7"
    assert len(gbc__pair(1, 2)) == 2
    refs = gbc__pair(gbc__Square(1.0), gbc__Square(2.0))
    assert refs[1].area() == 4.0


def test_gbc_protocol_bound() -> None:
    assert gbc__Bag[int]([3, 1, 2]).smallest() == 1
    assert gbc__Bag[str](["b", "a"]).smallest() == "a"
    assert gbc__Bag[gbc__Money]([gbc__Money(5), gbc__Money(2)]).smallest().cents == 2
    assert gbc__Bag[gbc__Ranked]([gbc__Ranked(9), gbc__Ranked(4)]).smallest().rank == 4
    assert gbc__smaller(2.5, 1.5) == 1.5
    assert gbc__smaller(gbc__Money(1), gbc__Money(7)).cents == 1
    # The stdlib's own `min`/`max` carry the same kind of bound.
    assert min([3, 1, 2]) == 1
    assert max([gbc__Money(1), gbc__Money(7)]).cents == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_gbc_bound_members, test_gbc_bound_members.__name__)
    registry.add_test_method(test_gbc_constraint_set_operators, test_gbc_constraint_set_operators.__name__)
    registry.add_test_method(test_gbc_unbounded_object_level, test_gbc_unbounded_object_level.__name__)
    registry.add_test_method(test_gbc_protocol_bound, test_gbc_protocol_bound.__name__)
