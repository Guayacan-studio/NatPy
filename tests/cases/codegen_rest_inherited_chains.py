# natpy-test: kind=case expect=run
# summary: a method two bases inherit from deeper classes, at another covariant depth or through a generic one; generators
#   over other iterables
# exercises: 01-type-system/classes-inheritance.md §1b, §5c
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Sequence

from natpy import __noexcept__
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class An:
    pass


class Ca(An):
    pass


class R0(ABC):
    def m(self) -> An:
        return An()

    @staticmethod
    def st(x: int) -> str:
        return "R0"

    def deep(self, x: int) -> str:
        return "R0deep"


class R1(R0):
    def m(self) -> Ca:
        return Ca()


class R2(R1):
    pass


class L0(ABC):
    def m(self, a: An | None = None) -> Ca:
        return Ca()

    @staticmethod
    def st(x: int) -> str:
        return "L0"

    def deep(self, x: int) -> str:
        return "L0deep"


class L1(L0):
    pass


class X(L1, R2):
    pass


class X2(X):
    def deep(self, x: int) -> str:
        return "X2"


class LG0[T]:
    def m(self, x: T) -> str:
        return "LG0" + str(x)


class LG1[T](LG0[T]):
    pass


class RG[T]:
    def m(self, x: T) -> str:
        return "RG" + str(x)


class XG(LG1[int], RG[int]):
    pass


def l(x: L0) -> str:
    return type(x.m()).__name__ + x.deep(1)


def r(x: R0) -> str:
    return type(x.m()).__name__ + x.deep(1) + x.st(1)


def rg(x: RG[int]) -> str:
    return x.m(1)


class A:
    @__noexcept__
    def g(self) -> Iterator[int]:
        return iter([1])

    def h(self, x: int, *, k: int = 1) -> Iterable[int]:
        return [x]

    def i(self, *, k: int = 1) -> Iterable[int]:
        return [k]

    @staticmethod
    def sn(x: int) -> int:
        return x

    @staticmethod
    def sg(x: int) -> Iterable[int]:
        return [x]

    def go(self) -> str:
        return str(list(self.g())) + str(list(self.h(1, k=2))) + str(list(self.i(k=4)))


class B(A):
    @__noexcept__
    def g(self) -> Iterator[int]:
        yield 3

    def h(self, x: int, *, k: int = 1) -> Iterator[int]:
        yield x
        yield k

    def i(self, *, k: int = 1) -> Iterator[int]:
        yield k
        yield k


def test_c1() -> None:
    assert show(l(X()), r(X()), l(X2()), r(X2()), r(R1()), rg(XG())) == (
        "CaL0deep CaL0deepL0 CaX2 CaX2L0 CaR0deepR0 LG01"
    )
    assert show(A().go(), B().go()) == ("[1][1][4] [3][1, 2][4, 4]")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_c1, test_c1.__name__)
