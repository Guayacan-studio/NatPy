# natpy-test: kind=case expect=run
# summary: static and class methods reached through an instance: over an exception base, a diamond, *args, generators,
#   defaults before *args
# exercises: 01-type-system/classes-inheritance.md §5e
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Protocol

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class E1(ValueError):
    @staticmethod
    def st(x: int) -> str:
        return "E1"

    @classmethod
    def cm(cls, x: int) -> str:
        return "E1c"

    def call(self) -> str:
        return self.st(1) + self.cm(2)


class E2(E1):
    @staticmethod
    def st(x: int) -> str:
        return "E2"

    @classmethod
    def cm(cls, x: int) -> str:
        return "E2c"


class E3(E2):
    @staticmethod
    def st(x: int, y: int = 3) -> str:
        return "E3" + str(y)


class A(ABC):
    @staticmethod
    def st(x: int) -> int:
        return 1

    def go(self) -> int:
        return self.st(5)


class B(A):
    pass


class C(A):
    pass


class D(B, C):
    @staticmethod
    def st(x: int) -> int:
        return 4


class F(B, C):
    pass


def test_s1() -> None:
    es: list[E1] = [E1(), E2(), E3()]
    assert show([e.call() for e in es]) == ("['E1E1c', 'E2E2c', 'E33E2c']")
    xs: list[A] = [B(), C(), D(), F()]
    assert show([x.go() for x in xs]) == ("[1, 1, 4, 1]")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s1, test_s1.__name__)
