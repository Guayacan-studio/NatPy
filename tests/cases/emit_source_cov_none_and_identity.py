# natpy-test: kind=case expect=run
# summary: the None a call returns as an operand of a class's operators, forward and reflected; functions, static, class
#   and bound methods, nested functions and lambdas compared with `==` and `is`
# exercises: 03-semantics/operators-dunders.md
from __future__ import annotations

from collections.abc import Callable
from natpy import value_type
from dataclasses import dataclass
from test_registry import ITestRegistry

LOG: list[str] = []


def note(*items: object | None) -> None:
    LOG.append(" ".join([str(x) for x in items]))


def taken() -> str:
    text = "; ".join(LOG)
    LOG.clear()
    return text


def nothing() -> None:
    note("n")


class R:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def __add__(self, o: int | None) -> int:
        return -2 if o is None else o + self.v

    def __radd__(self, o: int | None) -> int:
        return -1 if o is None else o

    def __sub__(self, o: R | None) -> int:
        return -3 if o is None else self.v - o.v

    def __rsub__(self, o: R | None) -> int:
        return -4 if o is None else 0

    def __truediv__(self, o: R | None) -> str:
        return "none" if o is None else "r"

    def __rtruediv__(self, o: str | None) -> str:
        return "rnone" if o is None else o

    def __lt__(self, o: R | None) -> bool:
        return o is None

    def __getitem__(self, o: int | None) -> int:
        return -9 if o is None else o

    def __contains__(self, o: int | None) -> bool:
        return o is None


class B:
    def __iadd__(self, o: int | None) -> B:
        note("iadd", o is None)
        return self

    def __mul__(self, o: object | None) -> bool:
        return o is None


@value_type
@dataclass
class V:
    x: int

    def __add__(self, o: V | None) -> int:
        return -1 if o is None else o.x

    def __radd__(self, o: V | None) -> int:
        return -5 if o is None else o.x

    def __mod__(self, o: int | None) -> int:
        return -6 if o is None else o


class G[T]:
    def __add__(self, o: T | None) -> bool:
        return o is None

    def __radd__(self, o: T | None) -> bool:
        return o is None


class Static:
    @staticmethod
    def s() -> int:
        return 1

    @staticmethod
    def t() -> int:
        return 1

    @staticmethod
    def u(x: int) -> int:
        return x

    @classmethod
    def c(cls) -> int:
        return 1

    @classmethod
    def d(cls) -> int:
        return 1

    def m(self) -> int:
        return 1

    def k(self) -> int:
        return 1


class Sub(Static):
    @staticmethod
    def s() -> int:
        return 2


def one() -> int:
    return 1


def other() -> int:
    return 1


def text(x: str) -> str:
    return x


class P:
    n: int

    def __init__(self) -> None:
        self.n = 0

    @property
    def cb(self) -> Callable[[], int]:
        self.n += 1
        note("cb", self.n)
        return one


def none_operands() -> None:
    r = R(1)
    note(r + nothing(), nothing() + r, R(2) + nothing(), nothing() + R(3))
    note(r - nothing(), nothing() - r, r / nothing(), nothing() / r)
    note(r < nothing(), nothing() in r, nothing() not in r)
    note(V(1) + nothing(), nothing() + V(1), V(1) % nothing())
    note(r + None, None + r, V(1) + None, None + V(1), r - None, None - r)
    note(B() * nothing(), B() * None, B() * 3)
    b = B()
    b += nothing()
    b += None
    b += 1
    g = G[int]()
    note(g + nothing(), nothing() + g, G[str]() + nothing(), g + 1)


def same_function() -> None:
    note(Static.s == Static.t, Static.s == Static.s, Static.s is Static.t, Static.s is Static.s)
    note(Static.s != Static.t, Static.s is not Static.t)
    note(Static.s == Static.u, Static.s == Sub.s, Static.t == Sub.t, Static.t is Sub.t)
    note(Static.c == Static.d, Static.c == Static.c, Static.c != Static.d)
    note(Static.s == one, one == Static.s, Static.c == one, Static.s == Static.c)
    note(one == other, one is other, one == one, one is one, one == text, one != other)
    x = Static()
    note(x.m == x.m, x.m == x.k, x.s == x.t, x.s == x.s, x.t == Static.t, x.c == x.d, x.c == x.c, x.c == Static.c)

    def a() -> int:
        return 1

    def b() -> int:
        return 1

    k = 3

    def c(q: int) -> int:
        return k + q

    note(a == a, a is a, a != a, a is not a, b == b)
    note(c == c, c is c, c == text, a == one, one == a)
    e: Callable[[], int] = one
    note(e == one, one == e, e is one, e == Static.s, Static.s == e, e == other)
    w: Callable[[], int] = Static.s
    note(w == Static.s, w == Static.t, w is Static.s)
    l = a
    note(l is l, l == l)
    z = lambda: 1
    y = lambda: 1
    note(z == z, z is z, y != y)
    p = P()
    note(p.cb == p.cb, p.cb is p.cb, p.n)


def test_none_operands() -> None:
    LOG.clear()
    none_operands()
    assert taken() == (
        "n; n; n; n; -2 -1 -2 -1; n; n; n; n; -3 -4 none rnone; n; n; n; True True False; n; n; n; -1 -5 -6; "
        "-2 -1 -1 -5 -3 -4; n; True True False; n; iadd True; iadd True; iadd False; n; n; n; "
        "True True True False"
    )


def test_same_function() -> None:
    LOG.clear()
    same_function()
    assert taken() == (
        "False True False True; True True; False False True True; False True True; False False False False; "
        "False False True True False True; True False False True True False True True; "
        "True True False False True; True True False False False; True True True False False False; "
        "True False True; True True; True True False; cb 1; cb 2; cb 3; cb 4; True True 4"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_none_operands, test_none_operands.__name__)
    registry.add_test_method(test_same_function, test_same_function.__name__)
