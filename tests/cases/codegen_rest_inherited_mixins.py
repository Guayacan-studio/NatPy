# natpy-test: kind=case expect=run
# summary: a choice between bases behind a base without the method; an operator whose operand is a number, an interface or
#   an optional class
# exercises: 01-type-system/classes-inheritance.md §1b, 03-semantics/operators-dunders.md §3
from __future__ import annotations

from abc import ABC, abstractmethod

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class R0(ABC):
    def m(self, x: int) -> str:
        return "R0"

    @staticmethod
    def n(x: int) -> int:
        return 1

    def go(self) -> str:
        return str(self.n(3))


class R1(R0):
    def m(self, x: int, y: int = 2) -> str:
        return "R1" + str(y)


class L(ABC):
    def m(self, x: int, y: int = 2) -> str:
        return "L" + str(y)


class M(ABC):
    def other(self) -> int:
        return 1


class X(L, R1):
    def m(self, x: int, y: int = 2) -> str:
        return "X" + str(y)


class Y(M, L, R1):
    pass


class Y0(Y):
    pass


class LL(L):
    pass


class RR(R1):
    pass


class W(M, LL, RR):
    pass


class A:
    v: int = 1

    def __add__(self, o: int) -> str:
        return "A+" + str(o)

    def __mul__(self, o: Num) -> str:
        return "A*"

    def __sub__(self, o: A | None) -> str:
        return "A-"


class Num(ABC):
    @abstractmethod
    def val(self) -> int: ...


class B(A, Num):
    def __radd__(self, o: int) -> str:
        return "rB" + str(o)

    def __rmul__(self, o: A) -> str:
        return "rB*"

    def __rsub__(self, o: A) -> str:
        return "rB-"

    def val(self) -> int:
        return 2


def r0(r: R0) -> str:
    return r.m(1)


def r1(r: R1) -> str:
    return r.m(1) + r.m(1, 5)


def l(r: L) -> str:
    return r.m(1) + r.m(1, 5)


def onn(a: A, b: A | None) -> str:
    return a - b


def test_t1() -> None:
    assert show(r0(X()), r1(X()), l(X()), r0(Y()), r1(Y()), l(Y0()), r0(W()), r1(W()), l(W()), Y().other()) == (
        "X2 X2X5 X2X5 L2 L2L5 L2L5 L2 L2L5 L2L5 1"
    )
    a = A()
    b = B()
    n: Num = b
    assert show(a + 1, b + 1, 1 + b, a * b, a * n, a - b, a - a, b - a) == ("A+1 A+1 rB1 rB* rB* rB- A- A-")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_t1, test_t1.__name__)
