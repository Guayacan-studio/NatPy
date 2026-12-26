# natpy-test: kind=case expect=run
# summary: super() methods, generics and properties, with one that returns None; Base.method(self) in a closure;
#   super().__init__ of a base that inherits a dataclass's or only object's; exceptions raised through cls, a
#   factory and *args, and one that has its own cause; augmented stores through chains of fields and a property
# exercises: 01-type-system/classes-inheritance.md, 02-runtime-library/exceptions.md
from __future__ import annotations

import copy
from collections.abc import Iterator
from dataclasses import dataclass
from typing import ClassVar
from test_registry import ITestRegistry
LOG: list[str] = []


class A:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def m(self, k: int = 0) -> int:
        return self.v + k

    @property
    def p(self) -> int:
        return self.v

    @p.setter
    def p(self, x: int) -> None:
        self.v = x

    @property
    def nothing(self) -> None:
        LOG.append("nothing")

    def g[T](self, x: T) -> T:
        return x

    def __add__(self, o: int) -> int:
        return self.v + o


class B(A):
    def m(self, k: int = 0) -> int:
        return 100

    def lam(self) -> int:
        return sum([super().m(i) for i in range(2)]) + super().p

    def unb(self) -> int:
        f = lambda: A.m(self, 2)
        return f() + A.m(self)

    def bump(self) -> int:
        self.p += 5
        return self.v

    def non(self) -> bool:
        x: object | None = super().nothing
        return x is None

    def shown(self) -> str:
        return str(super().nothing)

    def gen(self) -> int:
        return super().g(4) + A.g(self, 5)


class C(B):
    pass


@dataclass
class DA:
    a: int


class DB(DA):
    pass


class DC(DB):
    b: int

    def __init__(self, a: int) -> None:
        super().__init__(a)
        self.b = a + 1


@dataclass(init=False)
class DI:
    a: int = 3


class DJ(DI):
    c: int

    def __init__(self) -> None:
        super().__init__()
        self.c = self.a


class Ex(Exception):
    cause: str

    def __init__(self, m: str) -> None:
        super().__init__(m)
        self.cause = m

    @classmethod
    def boom(cls, m: str) -> None:
        raise cls(m)


class Ey(Ex):
    pass


def raises(xs: list[str], mk: list[Ex]) -> list[str]:
    out: list[str] = []
    try:
        raise ValueError(*xs)
    except ValueError as e:
        out.append(str(e.args))
    try:
        Ex.boom("q")
    except Ex as e:
        out.append(e.cause)
    try:
        try:
            raise KeyError("k")
        except KeyError as k:
            raise Ey("z") from k
    except Ey as e:
        out.append(f"{e.cause}{e.__cause__ is None}{e}")

    def factory(m: str) -> Ex:
        return Ex(m)
    try:
        raise factory("f")
    except Ex as e:
        out.append(e.cause)
    return out


class Prop:
    a: A
    b: B

    def __init__(self) -> None:
        self.a = A(1)
        self.b = B(2)

    @property
    def q(self) -> A:
        return self.a

    def me(self) -> Prop:
        return self


class Deep:
    p: Prop
    xs: list[int]

    def __init__(self) -> None:
        self.p = Prop()
        self.xs = [1, 2]

    def go(self) -> list[int]:
        self.p.a.v += 1
        self.xs[0] += self.p.a.v
        self.p.a.v += self.xs[0]
        self.p.q.v += 1
        self.p.me().b.v += self.xs[0]
        return [self.p.b.v, self.p.a.v, self.xs[0]]


class Count:
    total: ClassVar[int] = 0
    n: int

    def __init__(self) -> None:
        Count.total += 1
        self.n = 0


def counts() -> int:
    a = Count()
    b = Count()
    return type(b).total + Count.total


class Num:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def over(self, d: Den) -> str:
        return self / d


class Den:
    def __rtruediv__(self, o: Num) -> str:
        return f"{o.n}/den"


class Wide:
    def m(self, a: int, *, k: int = 1) -> A:
        return A(a + k)


class Narrow(Wide):
    def m(self, a: int, *, k: int = 2) -> B:
        return B(a * k)
SHARED: A = A(3)


def drop_shared() -> int:
    global SHARED
    n = SHARED.v
    del SHARED
    return n


class Iv:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __iadd__(self, o: Iv) -> Iv:
        self.n += o.n
        return self

    def twice(self) -> int:
        t = Iv(1)
        t += self
        return t.n


def test_super_and_stores() -> None:
    b = C(5)
    assert b.lam() == 16
    assert b.unb() == 12
    assert b.bump() == 10
    assert b.non()
    assert b.gen() == 9
    assert b.shown() == "None"
    assert A.g(b, 6) == 6
    assert str(LOG) == "['nothing', 'nothing']"
    assert b + 3 == 13
    assert DC(1).b == 2
    assert DC(2).a == 2
    assert DJ().c == 3
    assert str(raises(["a", "b"], [])) == '["(\'a\', \'b\')", \'q\', \'zFalsez\', \'f\']'
    assert str(Deep().go()) == '[5, 6, 3]'
    assert counts() == 4
    assert Iv(4).twice() == 5
    assert Num(1).over(Den()) == "1/den"
    assert Narrow().m(3).v == 6
    assert Narrow().m(3, k=4).v == 12
    assert Wide().m(1).v == 2
    assert drop_shared() == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_super_and_stores, test_super_and_stores.__name__)
