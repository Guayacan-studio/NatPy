# natpy-test: kind=case expect=run
# summary: overrides of methods with keyword-only parameters: the same ones, another type, one more default, generic
#   classes
# exercises: 03-semantics/functions-and-calls.md §8
from __future__ import annotations

from abc import ABC, abstractmethod

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class An:
    pass


class Ca(An):
    pass


class A[T]:
    def m(self, *, k: int = 1, t: T | None = None) -> str:
        return "A" + str(k)

    def n(self, u: int, *, k: int = 1) -> str:
        return "An" + str(k)

    @staticmethod
    def s(*, k: int = 1) -> str:
        return "As" + str(k)

    def _p(self, *, k: int = 1) -> str:
        return "p"

    def w(self, *, k: int) -> str:
        return "Aw" + str(k)

    def x(self, *, k: int = 1) -> str:
        return "Ax" + str(k)

    def y(self, *, k: float = 1) -> str:
        return "Ay" + str(k)


class B(A[int]):
    def m(self, *, k: int = 1, t: int | None = None) -> str:
        return "B" + str(k)

    def n(self, u: int, *, k: int = 1) -> str:
        return "Bn" + str(k)

    @staticmethod
    def s(*, k: int = 1) -> str:
        return "Bs" + str(k)

    def w(self, *, k: int = 4) -> str:
        return "Bw" + str(k)

    def x(self, a: int = 3, *, k: int = 1) -> str:
        return "Bx" + str(k)

    def y(self, *, k: object = 1.0) -> str:
        return "By" + str(k)


class C(B):
    def m(self, *, k: int = 1, t: int | None = None) -> str:
        return "C" + str(k)


class D[T](A[T]):
    def m(self, *, k: int = 1, t: T | None = None) -> str:
        return "D" + str(k)


class E(D[str]):
    def m(self, *, k: int = 1, t: str | None = None) -> str:
        return "E" + str(k)


class F(D[str]):
    def m(self, *, k: int = 1, t: object | None = None, z: int = 2) -> str:
        return "F" + str(k) + str(z)


def go(a: A[int]) -> str:
    return a.m(k=2) + a.m() + a.w(k=4) + a.x() + a.x(k=5) + a.y() + a.y(k=2.5)


def go2(a: A[str]) -> str:
    return a.m(k=2, t="q") + a.m()


def test_s5() -> None:
    assert show(
        go(B()),
        go(C()),
        go2(D[str]()),
        go2(E()),
        go2(F()),
        B().n(1),
        D[int]().w(k=3),
        B.s(k=2),
        A[int].s(),
        B().w(),
        B().x(3),
    ) == ("B2B1Bw4Bx1Bx5By1.0By2.5 C2C1Bw4Bx1Bx5By1.0By2.5 D2D1 E2E1 F22F12 Bn1 Aw3 Bs2 As1 Bw4 Bx1")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s5, test_s5.__name__)
