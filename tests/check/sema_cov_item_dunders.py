# Keys of builtin containers and of classes with item dunders: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
from collections.abc import Iterator
from enum import IntEnum
from math import pi, sqrt
from typing import Protocol, overload
from cython.libcpp import vector


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x

    def m(self, a: int = 1) -> int:
        return a

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class D(C):
    pass


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v

    @classmethod
    def make(cls, v: T) -> Box[T]:
        return cls(v)

    @staticmethod
    def zero() -> int:
        return 0

    def conv[U](self, u: U) -> U:
        return u


def fn(a: int, b: str = "x") -> int:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


gvar: int = 1


class I1:
    def __getitem__(self, k: float) -> int:
        return 1


class I2:
    def __getitem__(self, k: Box[int]) -> int:
        return 1


class I3:
    def __getitem__(self, k: C) -> int:
        return 1


class I4:
    def __getitem__(self, k: int) -> int:
        return 1

    def __setitem__(self, k: int) -> None:
        pass


class I5:
    @overload
    def __getitem__(self, k: int) -> int: ...
    @overload
    def __getitem__(self, k: slice) -> int: ...
    def __getitem__(self, k: object) -> int:
        return 1


class I6:
    def __getitem__(self, k: str | None) -> int:
        return 1


def user_item_dunders(a: I1, b: I2, c: I3, d: I4, e: I5, g: I6, nb: cython.bint, ni: cython.int, vec: vector[cython.int], xs: list[int], cn: C | None) -> None:
    a[1]
    a[1.5]
    b[Box(1)]
    c[D(1)]
    d[True]
    d[nb]
    d[ni]
    e[1]
    g["a"]
    g[None]
    vec[nb]
    xs[nb]
    xs[Level.LOW]


def container_keys(d: dict[tuple[object, int], int], e: dict[tuple[int, ...], int], t: tuple[int, int], s: dict[str, int], sn: str | None, l: list, g: dict) -> None:
    d[t]
    d[(1, 2)]
    e[t]
    e[missing]  # ERR name 'missing' is not defined
    d[missing]  # ERR name 'missing' is not defined
    s[sn]  # ERR incompatible type: a possibly-None key for a 'dict[str, int]'
    s[None]  # ERR incompatible type: a possibly-None key for a 'dict[str, int]'
    if sn is not None:
        s[sn]
    l[0]
    g[0]
    [][0]
    {}["a"]
    list()[0]
    sqrt[0]  # ERR 'Callable[[float], float]' object is not subscriptable
    C[0]  # ERR 'type[C]' object is not subscriptable
    Box[int]
    Box[int, int]
    dict[str, int]
    q = lambda: 1
    q[0]  # ERR 'Callable[[], int]' object is not subscriptable
    gvar[0]  # ERR 'int' object is not subscriptable
    fn[0]
    Protocol[0]  # ERR 'type[Protocol]' object is not subscriptable
    pi[0]  # ERR 'float' object is not subscriptable


def user_item_dunders_rejected(a: I1, b: I2, c: I3, d: I4, e: I5, g: I6, nb: cython.bint, ni: cython.int, vec: vector[cython.int], xs: list[int], cn: C | None) -> None:
    a["a"]  # ERR incompatible type: 'str' is not assignable to 'float'  # ERR subscript key of type 'str' does not match 'I1's item dunder key parameter of type 'float'
    b[Box("a")]  # ERR cannot convert 'Box[str]' to 'Box[int]': type parameter 'T' of 'Box' is invariant: 'str' does not exactly match 'int'  # ERR subscript key of type 'Box[str]' does not match 'I2's item dunder key parameter of type 'Box[int]'
    c[cn]  # ERR cannot use a possibly-None value of type 'C | None' where 'C' (not nullable) is expected: narrow it first (e.g. 'assert x is not None')  # ERR subscript key of type 'C | None' does not match 'I3's item dunder key parameter of type 'C'
    c[1]  # ERR incompatible type: 'int' is not assignable to 'C'  # ERR subscript key of type 'int' does not match 'I3's item dunder key parameter of type 'C'
    c[None]  # ERR cannot assign None to a value of type 'C': its type is not nullable here (write 'C | None' on the target to allow None)  # ERR subscript key of type 'None' does not match 'I3's item dunder key parameter of type 'C'
    d[1] = 2  # ERR 'I4.__setitem__' has no parameter for the key and the value of a subscript
    d["a"]  # ERR incompatible type: 'str' is not assignable to 'int'  # ERR subscript key of type 'str' does not match 'I4's item dunder key parameter of type 'int'
    d[missing]  # ERR name 'missing' is not defined
    d[1.5]  # ERR incompatible type: 'float' is not assignable to 'int'  # ERR subscript key of type 'float' does not match 'I4's item dunder key parameter of type 'int'
    e["a"]  # ERR incompatible type: 'str' is not assignable to 'int'  # ERR subscript key of type 'str' does not match 'I5's item dunder key parameter of type 'int'
    g[1]  # ERR incompatible type: 'int' is not assignable to 'str'  # ERR subscript key of type 'int' does not match 'I6's item dunder key parameter of type 'str | None'
    xs[missing]  # ERR name 'missing' is not defined
    xs[gen]  # ERR subscript key of type 'function' is neither 'int' nor a 'SupportsIndex'/'slice' (unions.md §4)
    vec[missing]  # ERR name 'missing' is not defined
    vec[1:2]  # ERR 'cython.libcpp.vector[cython.int]' is indexed with an integer, not a slice
    vec["a"]  # ERR 'cython.libcpp.vector[cython.int]' is indexed with an integer, not 'str'


def __main__() -> int:
    return 0
