# natpy-test: kind=case expect=run
# summary: functions, overloads, generics, static and class methods and self as Callable values and arguments; calls
#   through a field; None-typed calls, generators and *args filled with self at borrowed parameters; generic
#   calls with keyword-only parameters
# exercises: 03-semantics/functions-and-calls.md, 01-type-system/unions.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from functools import wraps, lru_cache
from typing import overload
from test_registry import ITestRegistry


class R:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __call__(self, k: int) -> int:
        return self.n + k

    def me(self) -> int:
        return run(self) + tag(self, 1)

    def many(self) -> int:
        return total(self, R(5))

    def cb(self) -> Callable[[int], int]:
        return self.__call__


@overload
def ov(x: int) -> int: ...


@overload
def ov(x: str) -> str: ...


def ov(x: int | str) -> int | str:
    return x


class St:
    @overload
    @staticmethod

    def f(x: int, y: int) -> None: ...

    @overload
    @staticmethod

    def f(x: str, y: int) -> None: ...

    @staticmethod
    def f(x: int | str, y: int) -> None:
        LOG.append(str(x))

    @overload
    @classmethod

    def g(cls, x: int) -> int: ...

    @overload
    @classmethod

    def g(cls, x: str) -> int: ...

    @classmethod
    def g(cls, x: int | str) -> int:
        return 1

    @staticmethod
    def h[T](x: T) -> T:
        return x

    @classmethod
    def c[T](cls, x: T) -> T:
        return x
LOG: list[str] = []


def gid[T](x: T) -> T:
    return x


def gkw[T](x: T, *, n: int = 0, m: int = 1) -> int:
    return n + m


def run(f: Callable[[int], int]) -> int:
    return f(1)


def tag(r: R, k: int) -> int:
    return r.n + k


def total(*rs: R) -> int:
    return sum(r.n for r in rs)


def plain(x: int) -> int:
    return x * 2


def taken(*, key: Callable[[int], int], n: int = 0) -> int:
    return key(4) + n


def maybe(f: Callable[[int], int] | None) -> int:
    return 0 if f is None else f(2)


def usestr(f: Callable[[str], str] | None) -> str:
    return "" if f is None else f("q")


def use2(f: Callable[[int, int], None] | None) -> None:
    if f is not None:
        f(7, 8)


def use1(f: Callable[[str], int]) -> int:
    return f("a")


def read(r: R | None) -> int:
    return -1 if r is None else r.n


def none() -> None:
    LOG.append("none")


def add(xs: list[int], it: Iterable[int]) -> int:
    t = 0
    for x in it:
        t += x
    return t


def first(it: Iterator[int]) -> int:
    return next(it)


def opt[T](x: T | None, y: T) -> T:
    return y if x is None else x


class E(Exception):
    def why(self, *, k: int = 0, j: int = 1) -> str:
        return f"{k}{j}"

    def __add__(self, o: int) -> int:
        return o


class F(E):
    pass


class P:
    cb: Callable[[int], int]

    def __init__(self, cb: Callable[[int], int]) -> None:
        self.cb = cb

    def go(self) -> int:
        return self.cb(3)


def bound(p: P) -> int:
    return p.cb(1) + p.go()


def one_or_two(r: R, s: R, c: bool) -> int:
    return (r if c else s).me() + (r or s).n


def test_callables() -> None:
    r = R(3)
    sv = usestr(ov)
    assert r.me() == 8
    assert r.many() == 8
    assert r.cb()(4) == 7
    assert sv == "q"
    assert St.g(1) == 1
    assert St.h(4) == 4
    assert St.c(5) == 5
    assert gkw(1) == 1
    assert gkw(1, n=4) == 5
    f: Callable[[int], int] = ov
    g: Callable[[int], int] = gid
    h: Callable[[int], int] | None = gid
    assert f(2) == 2
    assert g(3) == 3
    assert run(gid) == 1
    assert run(plain) == 2
    assert taken(key=plain) == 8
    assert taken(key=lambda x: x, n=2) == 6
    assert taken(key=r) == 7
    assert maybe(plain) == 4
    assert maybe(None) == 0
    u: Callable[[int, int], None] | None = St.f
    use2(u)
    s = St()
    k: Callable[[int], int] = s.g
    assert str(LOG) == "['7']"
    assert k(3) == 1
    assert read(None) == -1
    assert read(r) == 3
    assert read(none()) == -1
    assert str(LOG) == "['7', 'none']"
    assert add([], (x for x in [1, 2])) == 3
    assert first(x for x in [4]) == 4
    assert opt(None, 3) == 3
    assert opt("b", "a") == "b"
    assert opt(4, 5) == 4
    assert F("x").why(k=2) == "21"
    assert F("y") + 3 == 3
    assert bound(P(plain)) == 8
    assert one_or_two(R(1), R(2), True) == 5
    assert not (h is None)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_callables, test_callables.__name__)
