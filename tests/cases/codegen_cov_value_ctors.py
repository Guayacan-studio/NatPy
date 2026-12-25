# natpy-test: kind=case expect=run
# summary: what a value type's constructor may write ahead of its body: chained targets, a walrus, a lambda, None, a field
#   read back, defaults that are shared, keyword-only parameters, a base's constructor in any place
# exercises: 01-type-system/value-vs-reference.md, 01-type-system/classes-inheritance.md
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


def twice(n: int) -> int:
    return n * 2


@value_type
@dataclass
class Base:
    b: int


@value_type
class Rich:
    a: int
    b: int
    f: Callable[[int], int]
    d: str | None
    e: float
    c: int

    def __init__(self, n: int, e: float = 0.5, *, tag: str = "t", more: list[int] = [1]) -> None:
        self.a = n
        self.f = lambda k: k + n
        self.d = None
        self.e = e
        self.b = self.a + len(more)
        self.c = self.total()

    def total(self) -> int:
        return self.a + self.b


@value_type
class Chained:
    a: int
    b: int

    def __init__(self, n: int) -> None:
        self.a = self.b = n


@value_type
class Walrus:
    a: int
    b: int

    def __init__(self, n: int) -> None:
        self.a = (k := twice(n)) + 1
        self.b = k


@value_type
class Lent:
    a: int
    xs: list[int] | None
    t: tuple[int, int]

    def __init__(self, a: int, xs: list[int] | None = []) -> None:
        """Ends the run with a loop."""
        self.t = (a, [a, a + 1][1])
        for i in range(3):
            a += i
        self.a = a
        self.xs = xs


@value_type
class Down(Base):
    c: int

    def __init__(self, n: int) -> None:
        super().__init__(n + 1)
        self.c = self.b * 2


@value_type
class Late(Base):
    c: int

    def __init__(self, n: int) -> None:
        self.c = n
        super().__init__((k := n) + 1)
        self.c += k


def test_value_ctors() -> None:
    r = Rich(3, tag="u")
    print(r.a, r.b, r.f(1), r.d, r.e, r.c)
    print(Chained(4).a, Chained(4).b, Walrus(2).a, Walrus(2).b)
    x = Lent(1)
    y = Lent(1, None)
    print(x.a, x.xs, x.t, y.xs is None)
    print(Down(1).b, Down(1).c, Late(2).b, Late(2).c)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_value_ctors, test_value_ctors.__name__)
