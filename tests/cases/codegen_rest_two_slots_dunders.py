# natpy-test: kind=case expect=run
# summary: an operator that fills the slots of two bases, one of a wider operand
# exercises: 01-type-system/classes-inheritance.md §1b, §5d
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
    def __add__(self, a: Ca) -> An:
        return An()

    def __getitem__(self, a: int) -> object:
        return 1


class R(ABC):
    def __add__(self, a: An) -> An:
        return An()

    def __getitem__(self, a: int) -> object:
        return 2


class X(L, R):
    def __add__(self, a: An) -> An:
        return Ca()

    def __getitem__(self, a: int) -> object:
        return 3


class Y(X):
    def __add__(self, a: An) -> An:
        return Ca()

    def __getitem__(self, a: int) -> object:
        return 4


class Z(X):
    def __add__(self, a: object) -> An:
        return Ca()

    def __getitem__(self, a: object) -> object:
        return 5


def l(x: L) -> str:
    return type(x + Ca()).__name__ + str(x[0])


def r(x: R) -> str:
    return type(x + An()).__name__ + str(x[0])


def test_s3() -> None:
    assert show(l(X()), l(Y()), l(Z()), r(X()), r(Y()), r(Z())) == ("Ca3 Ca4 Ca5 Ca3 Ca4 Ca5")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s3, test_s3.__name__)
