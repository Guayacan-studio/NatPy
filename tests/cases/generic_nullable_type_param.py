# natpy-test: kind=case expect=run
# summary: `T | None` inside a generic body across every substitution of T (value, reference,
#   value-type struct, and an already-nullable type argument), plus a `None` element in a list
#   literal and a nullable generic type alias
# exercises: 01-type-system/generics.md §7, nullability.md, 02-runtime-library/collections.md

from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type
from typing import Iterable
from test_registry import ITestRegistry


class gnt__Item:
    label: str

    def __init__(self, label: str) -> None:
        self.label = label


@value_type
@dataclass(frozen=True)
class gnt__Vec2:
    x: float
    y: float


type gnt__Maybe[T] = T | None


class gnt__Box[T]:
    items: list[T]
    first: T | None

    def __init__(self, items: list[T]) -> None:
        self.items = items
        self.first = None

    def set_first(self, value: T) -> None:
        self.first = value

    def get(self, i: int) -> T:
        return self.items[i]

    # `T | None` as a return type, written both natively and through the alias.
    def find(self, item: T) -> T | None:
        for x in self.items:
            if x == item:
                return x
        return None

    def at(self, i: int) -> gnt__Maybe[T]:
        if i < len(self.items):
            return self.items[i]
        return None

    # `T | None` as a parameter, including a defaulted one, and as a local.
    def first_or(self, fallback: T | None = None) -> T | None:
        if len(self.items) == 0:
            return fallback
        return self.items[0]

    def get_or(self, i: int, fallback: T | None) -> T:
        if fallback is not None:
            return fallback
        return self.items[i]

    def none_local(self) -> T | None:
        held: T | None = None
        return held


# An inferred call whose parameter type is a non-deduced context for C++:
# `Nullable<T>` is an alias, and `Iterable[T | None]` also needs the argument's
# own `list[...]` to be matched through its base chain.
def gnt__count_none[T](items: Iterable[T | None]) -> int:
    n = 0
    for x in items:
        if x is None:
            n = n + 1
    return n


def gnt__first_or[T](items: list[T], fallback: T | None = None) -> T | None:
    if len(items) == 0:
        return fallback
    return items[0]


def test_gnt_value_type_arg() -> None:
    b = gnt__Box[int]([1, 2, 3])
    assert b.first is None
    b.set_first(7)
    assert b.first is not None
    assert b.get(0) == 1
    assert b.find(2) == 2
    assert b.find(9) is None
    assert b.at(0) == 1
    assert b.at(5) is None
    assert b.first_or() == 1
    assert b.get_or(1, None) == 2
    assert b.get_or(1, 99) == 99
    assert b.none_local() is None
    no_items: list[int] = []
    empty = gnt__Box[int](no_items)
    assert empty.first_or() is None
    assert empty.first_or(4) == 4


def test_gnt_reference_type_arg() -> None:
    a = gnt__Item("a")
    b = gnt__Box[gnt__Item]([a])
    assert b.first is None
    b.set_first(a)
    assert b.first is not None
    assert b.find(a) is a
    assert b.find(gnt__Item("other")) is None
    assert b.at(0) is a
    assert b.at(3) is None
    assert b.get_or(0, None) is a
    assert b.none_local() is None


def test_gnt_value_struct_type_arg() -> None:
    v = gnt__Vec2(1.0, 2.0)
    b = gnt__Box[gnt__Vec2]([v])
    assert b.find(v) == v
    assert b.find(gnt__Vec2(9.0, 9.0)) is None
    assert b.at(0) == v
    assert b.none_local() is None


# A nullable type ARGUMENT: `T | None` with `T = int | None` collapses to `int | None`,
# the way Python's own `Optional[Optional[int]]` is `Optional[int]`.
def test_gnt_nullable_value_type_arg() -> None:
    xs: list[int | None] = [1, None, 3]
    b = gnt__Box[int | None](xs)
    assert b.get(1) is None
    assert b.get(0) == 1
    assert b.find(None) is None
    assert b.find(7) is None
    assert b.at(0) == 1
    assert b.at(9) is None
    assert b.first is None
    b.set_first(None)
    assert b.first is None
    b.set_first(5)
    assert b.first is not None


def test_gnt_nullable_reference_type_arg() -> None:
    a = gnt__Item("a")
    xs: list[gnt__Item | None] = [a, None]
    b = gnt__Box[gnt__Item | None](xs)
    assert b.get(0) is a
    assert b.get(1) is None
    assert b.find(a) is a
    assert b.at(1) is None
    assert b.none_local() is None


def test_gnt_none_in_list_literal() -> None:
    # A `None` element makes the inferred element type nullable, with no annotation to say so.
    inferred = [1, None, 3]
    assert len(inferred) == 3
    assert inferred[1] is None
    assert inferred[0] == 1
    annotated: list[int | None] = [1, None, 3]
    assert gnt__count_none(annotated) == 1
    refs: list[gnt__Item | None] = [gnt__Item("x"), None]
    assert gnt__count_none(refs) == 1
    assert gnt__first_or(annotated) == 1
    no_ints: list[int] = []
    assert gnt__first_or(no_ints) is None
    assert gnt__first_or(no_ints, 8) == 8


def test_gnt_nullable_alias() -> None:
    m: gnt__Maybe[int] = None
    assert m is None
    m = 3
    assert m is not None
    r: gnt__Maybe[gnt__Item] = None
    assert r is None
    r = gnt__Item("z")
    assert r is not None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_gnt_value_type_arg, test_gnt_value_type_arg.__name__)
    registry.add_test_method(test_gnt_reference_type_arg, test_gnt_reference_type_arg.__name__)
    registry.add_test_method(test_gnt_value_struct_type_arg, test_gnt_value_struct_type_arg.__name__)
    registry.add_test_method(test_gnt_nullable_value_type_arg, test_gnt_nullable_value_type_arg.__name__)
    registry.add_test_method(test_gnt_nullable_reference_type_arg, test_gnt_nullable_reference_type_arg.__name__)
    registry.add_test_method(test_gnt_none_in_list_literal, test_gnt_none_in_list_literal.__name__)
    registry.add_test_method(test_gnt_nullable_alias, test_gnt_nullable_alias.__name__)
