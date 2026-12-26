# natpy-test: kind=case expect=run
# summary: a method two bases have and the class does not define: with defaults, keyword-only parameters, properties,
#   static, abstract and generic ones
# exercises: 01-type-system/classes-inheritance.md §1b
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class L(ABC):
    def m(self, a: int, b: int = 2, *, k: int = 1) -> str:
        return "L" + str(a) + str(b) + str(k)

    def n(self, a: int, b: int = 2) -> str:
        return "Ln" + str(a) + str(b)

    @staticmethod
    def s(a: int) -> str:
        return "Ls"

    @classmethod
    def c(cls, a: int) -> str:
        return "Lc"

    def _q(self) -> int:
        return 1

    @property
    def pr(self) -> int:
        return 1

    @abstractmethod
    def ab(self, a: int) -> int: ...
    def k(self, *, req: int, opt: int = 1) -> int:
        return req + opt


class R(ABC):
    def m(self, a: int, b: int = 2, *, k: int = 1) -> str:
        return "R" + str(a) + str(b) + str(k)

    def n(self, a: int) -> str:
        return "Rn" + str(a)

    @staticmethod
    def s(a: int) -> str:
        return "Rs"

    @classmethod
    def c(cls, a: int) -> str:
        return "Rc"

    def _q(self) -> int:
        return 2

    @property
    def pr(self) -> int:
        return 2

    @abstractmethod
    def ab(self, a: int) -> int: ...
    def k(self, *, req: int, opt: int = 1) -> int:
        return req - opt

    def sr(self) -> str:
        return self.s(1) + self.c(1)


class X(L, R):
    def ab(self, a: int) -> int:
        return a


class Y(X):
    def n(self, a: int, b: int = 2, c: int = 4) -> str:
        return "Yn" + str(a) + str(b) + str(c)

    @staticmethod
    def s(a: int) -> str:
        return "Ys"


class M(L, R):
    pass


class M2(M):
    def ab(self, a: int) -> int:
        return a + 7


class LG[T]:
    def m(self, t: T, *, k: T | None = None) -> str:
        return "LG" + str(k)

    def v(self, t: T) -> T:
        return t


class RG[T]:
    def m(self, t: T, *, k: T | None = None) -> str:
        return "RG" + str(k)

    def v(self, t: T) -> T:
        return t


class XG(LG[int], RG[int]):
    pass


class XT[T](LG[T], RG[T]):
    pass


class XE[T](ValueError, LG[T]):
    pass


def l(x: L) -> str:
    return x.m(1) + x.m(1, 3, k=4) + x.n(1) + x.n(1, 5) + str(x.pr) + str(x.ab(3)) + str(x.k(req=4))


def r(x: R) -> str:
    return x.m(1) + x.m(1, 3, k=4) + x.n(1) + str(x.pr) + str(x.ab(3)) + x.sr() + str(x.k(req=4, opt=5))


def rg(x: RG[int]) -> str:
    return x.m(1) + x.m(1, k=4) + str(x.v(5))


def test_s8() -> None:
    assert show(l(X()), r(X()), l(Y()), r(Y()), l(M2()), r(M2())) == (
        "L121L134Ln12Ln15135 L121L134Ln1213LsLc9 L121L134Yn124Yn154135 L121L134Yn12413YsLc9 "
        "L121L134Ln12Ln151105 L121L134Ln12110LsLc9"
    )
    assert show(rg(XG()), rg(XT[int]()), XE[int]().v(3), X().n(1), Y().n(1)) == ("LGNoneLG45 LGNoneLG45 3 Ln12 Yn124")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s8, test_s8.__name__)
