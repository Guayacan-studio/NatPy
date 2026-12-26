# natpy-test: kind=case expect=run
# summary: `is` between values of a type parameter runs no `__eq__`, one of a @value_type included, and compares a `T` with a
#   `T | None`; `==` of a generic dataclass whose base is generic
# exercises: 01-type-system/generics.md, 01-type-system/value-vs-reference.md
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum

from natpy import value_type
from test_registry import ITestRegistry

SEEN: list[Loud] = []


@value_type
@dataclass
class Loud:
    x: int
    y: float
    tag: str | None

    def __eq__(self, other: object) -> bool:
        SEEN.extend([Loud(1, 0.0, None) for _ in range(20000)])
        return True


@value_type
@dataclass
class Pair[T]:
    a: T


@value_type
@dataclass
class Tagged[T](Pair[T]):
    inner: Loud
    b: T


class Color(Enum):
    RED = 1
    BLUE = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Node:
    def __eq__(self, other: object) -> bool:
        raise ValueError("never asked")

    def __hash__(self) -> int:
        return 1


def same[T](a: T, b: T) -> bool:
    return a is b


def differ[T](a: T, b: T) -> bool:
    return a is not b


def same_opt[T](a: T, b: T | None) -> bool:
    return a is b


def opt_same[T](a: T | None, b: T) -> bool:
    return a is b


def both_opt[T](a: T | None, b: T | None) -> bool:
    return a is b


def find[T](xs: list[T], v: T) -> int:
    n = 0
    for x in xs:
        if x is v:
            n += 1
    return n + len([1 for x in xs if x is v])


def test_values() -> None:
    SEEN.extend([Loud(1, 1.5, "a"), Loud(2, 1.5, "a"), Loud(1, 2.5, None)])
    first = SEEN[0]
    print(find(SEEN, first), same(first, first), differ(first, SEEN[1]), same(first, SEEN[2]), len(SEEN))
    t = Tagged("p", first, "q")
    print(same(t, t), same(t, Tagged("p", SEEN[1], "q")), len(SEEN))
    print(same((first, 1), (SEEN[1], 1)), same((first, 1), (first, 2)), len(SEEN))


def every[T](v: T, other: T) -> str:
    marks = [same(v, v), same(v, other), same_opt(v, v), same_opt(v, None), opt_same(None, v), opt_same(v, v),
             both_opt(v, v), both_opt(v, None), both_opt(None, None) if v is not None else True]
    return "".join(["1" if m else "0" for m in marks])


def test_with_none() -> None:
    n, m = Node(), Node()
    loud, other = Loud(1, 1.5, "a"), Loud(2, 1.5, "a")
    print(every(1, 2), every("a", "b"), every(1.5, 2.5), every(True, False), every(Color.RED, Color.BLUE))
    print(every(n, m), every(Level.LOW, Level.HIGH), every([1], [1]), every((1, "a"), (2, "a")), every(loud, other))


def test_nan() -> None:
    nan = float("nan")
    print(same(nan, nan), same_opt(nan, nan), nan == nan)


def test_generic_equality() -> None:
    print(Pair(1) == Pair(1), Pair("a") == Pair("b"))


@value_type
@dataclass
class Wide[T](Pair[T]):
    b: T


def test_inherited_fields() -> None:
    print(Wide(1, 2) == Wide(1, 2), Wide(3, 2) == Wide(1, 2), Wide("a", "b"), same(Wide(1, 2), Wide(4, 2)))


@value_type
class Bare:
    x: int
    y: float

    def __init__(self, x: int, y: float) -> None:
        self.x = x
        self.y = y


@value_type
@dataclass(eq=False)
class NoEq:
    x: float
    tag: str


@value_type
@dataclass
class Point:
    x: float
    y: float


@value_type
@dataclass
class Label:
    at: Point
    text: str


def test_values_compared_by_the_runtime() -> None:
    nan = float("nan")
    b, n, p, label = Bare(1, nan), NoEq(nan, "a"), Point(nan, 1.0), Label(Point(nan, 1.0), "t")
    print(same(b, b), same(b, Bare(2, nan)), same(n, n), same(n, NoEq(1.0, "a")), same(p, p), same(p, Point(1.0, 1.0)))
    print(same(label, label), same(label, Label(Point(1.0, 1.0), "t")), same_opt(p, p), same((p, 1), (p, 2)))


@value_type
@dataclass
class Holder:
    items: list[int]


@value_type
@dataclass
class Nested:
    at: Holder
    table: dict[str, int]


@value_type
@dataclass
class Partly:
    x: int
    note: int = field(compare=False)


class Cell[T]:
    value: T
    stores: int

    def __init__(self, value: T) -> None:
        self.value = value
        self.stores = 0

    def put(self, value: T) -> None:
        if value is not self.value:
            self.value = value
            self.stores += 1


def test_equal_values_that_are_no_copies() -> None:
    held, nested, partly = Holder([1]), Nested(Holder([1]), {"a": 1}), Partly(1, 2)
    print(same(held, held), same(held, Holder([1])), same((held, 1), (Holder([1]), 1)))
    print(same(nested, nested), same(nested, Nested(Holder([1]), {"a": 1})))
    print(same(partly, partly), same(partly, Partly(1, 3)), partly == Partly(1, 3))
    print(same(0.0, -0.0), same((0.0, 1), (-0.0, 1)))
    cell = Cell(Holder([]))
    other: list[int] = []
    cell.put(Holder(other))
    other.append(5)
    print(cell.stores, cell.value.items)



def swapped[T](a: T | None, b: T) -> bool:
    return a is b


def both[T](a: T | None, b: T | None) -> bool:
    return a is b


def test_other_values_beside_none() -> None:
    print(same_opt(1, 2), swapped(1, 2), swapped(None, 2), both(1, 2), both(None, 2), both(2, None), swapped("a", "b"))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_values, test_values.__name__)
    registry.add_test_method(test_with_none, test_with_none.__name__)
    registry.add_test_method(test_nan, test_nan.__name__)
    registry.add_test_method(test_generic_equality, test_generic_equality.__name__)
    registry.add_test_method(test_inherited_fields, test_inherited_fields.__name__)
    registry.add_test_method(test_values_compared_by_the_runtime, test_values_compared_by_the_runtime.__name__)
    registry.add_test_method(test_equal_values_that_are_no_copies, test_equal_values_that_are_no_copies.__name__)
    registry.add_test_method(test_other_values_beside_none, test_other_values_beside_none.__name__)
