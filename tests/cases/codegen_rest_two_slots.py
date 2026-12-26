# natpy-test: kind=case expect=run
# summary: one method that fills the slots of two bases with other parameters or a narrower return, and dunders that do
# exercises: 01-type-system/classes-inheritance.md §1b, §5c, §5d
from __future__ import annotations

from abc import ABC, abstractmethod

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class An:
    pass


class Ca(An):
    pass


class L(ABC):
    @abstractmethod
    def m(self, a: Ca) -> An: ...


class R(ABC):
    @abstractmethod
    def m(self, a: An) -> An: ...


class R2(ABC):
    @abstractmethod
    def m(self, a: An, b: int = 1) -> Ca: ...


class X(L, R):
    def m(self, a: An) -> Ca:
        return Ca()


class Y(L, R2):
    def m(self, a: An, b: int = 1) -> Ca:
        return Ca()


class Z(X, R2):
    def m(self, a: An, b: int = 1) -> Ca:
        return Ca()


class W(Z):
    def m(self, a: An, b: int = 1, *c: int) -> Ca:
        return Ca()


class W2(Z):
    def m(self, a: An, b: int = 1) -> Ca:
        return Ca()


def l(x: L) -> str:
    return type(x.m(Ca())).__name__


def r(x: R) -> str:
    return type(x.m(An())).__name__


def r2(x: R2) -> str:
    return type(x.m(An(), 2)).__name__ + type(x.m(An())).__name__


def test_s2() -> None:
    assert show(
        l(X()), l(Y()), l(Z()), l(W()), l(W2()), r(X()), r(Z()), r(W()), r2(Y()), r2(Z()), r2(W()), r2(W2())
    ) == ("Ca Ca Ca Ca Ca Ca Ca Ca CaCa CaCa CaCa CaCa")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s2, test_s2.__name__)
