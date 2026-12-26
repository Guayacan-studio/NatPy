# natpy-test: kind=case expect=run
# summary: type parameters bounded by an enum kind -- `.value` and `.name`, comparison, containers and arithmetic of
#   `[E: Enum]`, `[E: IntEnum]` and `[E: StrEnum]`, on functions and classes -- and `is` between two values of a type
#   parameter, whatever it stands for
# exercises: 01-type-system/generics.md, 01-type-system/value-vs-reference.md
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, IntEnum, StrEnum

from natpy import value_type
from test_registry import ITestRegistry


class Color(Enum):
    RED = 1
    BLUE = "b"


class Level(IntEnum):
    LOW = 1
    HIGH = 5


class Mode(StrEnum):
    ON = "on"


def label[E: Enum](e: E, o: E) -> str:
    seen: dict[E, int] = {e: 1}
    seen[o] = 2
    xs = [e, o]
    k: object = e
    return f"{e.name}{e.value}{e}{e!r} {str(e)} {e == o} {e != o} {len(seen)} {xs.index(o)} {o in xs} {k == o} {hash(e) == hash(o)} {e is o}"


def low[E: IntEnum](e: E, o: E) -> str:
    seen = {e: 1, o: 2}
    return f"{e.value} {e + 1} {e < o} {e == o} {int(e)} {max(e, o)} {len(seen)} {-e} {e * 2.5} {[e, o].index(o)} {o == 5} {e in (1, 2)}"


def word[E: StrEnum](e: E, o: E) -> str:
    return f"{e.value} {e + 'x'} {e == o} {e.upper()} {len(e)} {e < o} {e[0]} {[e, o].count(o)}"


def plain(e: Enum) -> str:
    return e.name + str(e.value)


def lev(e: IntEnum) -> int:
    return e.value + 1


class Slot[E: Enum]:
    e: E

    def __init__(self, e: E) -> None:
        self.e = e

    def show(self) -> str:
        return self.e.name + str(self.e.value)


class Rank[E: IntEnum]:
    e: E
    best: E | None

    def __init__(self, e: E) -> None:
        self.e = e
        self.best = None

    def show(self) -> int:
        b = self.best
        self.best = self.e
        return self.e.value + (0 if b is None else b.value)


def test_enum_bounds() -> None:
    print(low(Level.HIGH, Level.LOW), low(Level.LOW, Level.LOW))
    print(label(Color.RED, Color.BLUE), label(Color.BLUE, Color.BLUE))
    print(word(Mode.ON, Mode.ON), plain(Color.BLUE), lev(Level.LOW))
    r = Rank(Level.HIGH)
    print(Slot(Color.RED).show(), r.show(), r.show())


@value_type
@dataclass
class Pt:
    x: int


class Node:
    n: int = 1


class Animal:
    def speak(self) -> str:
        return "?"


class Dog(Animal):
    pass


def same[T](a: T, b: T) -> bool:
    return a is b


def differs[T](a: T | None, b: T | None) -> bool:
    return a is not b


def bound[A: Animal](a: A, b: A, c: A | None) -> str:
    return f"{a is b} {a is not b} {a is c} {c is a} {c is None}"


class Cell[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def holds(self, o: T) -> bool:
        return self.v is o and o is self.v

    def has(self, xs: list[T]) -> bool:
        for x in xs:
            if x is self.v:
                return True
        return xs[0] is self.v


def inc(n: int) -> int:
    return n + 1


def test_identity() -> None:
    x = [1]
    n = Node()
    print(same(x, x), same([1], [1]), same("a", "b"), same(1, 1), same(1, 2), same(1.5, 1.5), same(True, False), same(n, n), same(n, Node()))
    print(differs(1, 1), differs(n, n), differs(n, None), same(Pt(1), Pt(2)), differs("a", None), same((1, 2), (1, 3)))
    print(Cell(n).holds(n), Cell(n).holds(Node()), Cell(3).holds(3), Cell(3).has([1, 3]), Cell(n).has([Node(), n]), Cell("q").has(["r"]))
    d = Dog()
    print(bound(d, d, None), bound(d, Dog(), d), bound(Animal(), d, d))
    f: Callable[[int], int] = inc
    print(same(f, f))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enum_bounds, test_enum_bounds.__name__)
    registry.add_test_method(test_identity, test_identity.__name__)
