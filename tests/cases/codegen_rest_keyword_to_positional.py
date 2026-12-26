# natpy-test: kind=case expect=run
# summary: an override that also takes positionally what its base takes by keyword only
# exercises: 01-type-system/classes-inheritance.md §5d
from __future__ import annotations

from abc import ABC, abstractmethod

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class A:
    def f(self, *, x: int) -> str:
        return "A" + str(x)

    def g(self, *, x: int = 1, y: int = 2) -> str:
        return "A" + str(x) + str(y)


class G[T]:
    def f(self, *, x: T) -> str:
        return "G" + str(x)


class B(A):
    def f(self, x: int) -> str:
        return "B" + str(x)

    def g(self, x: int = 1, *, y: int = 2) -> str:
        return "B" + str(x) + str(y)


class H[T](G[T]):
    def f(self, x: T) -> str:
        return "H" + str(x)


class H2(G[int]):
    def f(self, x: int, *r: int) -> str:
        return "H2" + str(x) + str(len(r))


def go(a: A) -> str:
    return a.f(x=3) + a.g() + a.g(y=5) + a.g(x=2, y=3)


def goh(g: G[int]) -> str:
    return g.f(x=4)


def test_positional() -> None:
    assert show(go(A()), go(B()), goh(G[int]()), goh(H[int]()), goh(H2()), B().f(1), H2().f(1, 2, 3)) == (
        "A3A12A15A23 B3B12B15B23 G4 H4 H240 B1 H212"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_positional, test_positional.__name__)
