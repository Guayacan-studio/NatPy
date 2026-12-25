# Lookups through odd bases, enum bounds, class descriptors and module variables: each line's exact diagnostics (testing.md §4)
from __future__ import annotations

import math
import cython
from abc import ABC, abstractmethod
from array import array
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from cython.libc.stdint import uint8_t
from cython.libcpp import vector
from enum import Enum, IntEnum, StrEnum
from typing import Callable, ClassVar, Final, Protocol, cast

from natpy import value_type
from natpy import __emit_cpp__, __opaque_body__
import copy
import json
import typing
import functools
from functools import partial, wraps, lru_cache
from typing import ParamSpec, TypeVar, final, Any, Generic, NoReturn, overload, runtime_checkable
from math import sqrt as msqrt
from cython.libcpp import unordered_map, unordered_set


class C:
    kind: ClassVar[int] = 1
    x: int
    items: list[int]

    def __init__(self, x: int = 0) -> None:
        self.x = x
        self.items: list[int] = []

    def m(self, a: int = 1) -> int:
        return self.x + a

    @property
    def p(self) -> int:
        return self.x

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


class D(C):
    def m(self, a: int = 1) -> int:
        return a


class Rich:
    def __add__(self, o: Rich) -> Rich:
        return self

    def __eq__(self, o: object) -> bool:
        return True

    def __hash__(self) -> int:
        return 1

    def __lt__(self, o: Rich) -> bool:
        return True

    def __len__(self) -> int:
        return 1

    def __getitem__(self, i: int) -> int:
        return i

    def __setitem__(self, i: int, v: int) -> None:
        pass

    def __contains__(self, i: int) -> bool:
        return True

    def __call__(self, i: int) -> int:
        return i

    def __neg__(self) -> Rich:
        return self

    def __bool__(self) -> bool:
        return True

    def __iter__(self) -> Iterator[int]:
        return iter([1])

    def __enter__(self) -> Rich:
        return self

    def __exit__(self, a: object, b: object, c: object) -> None:
        pass


@value_type
@dataclass
class V:
    a: int
    b: float = 0.0


@dataclass
class DC:
    a: int
    b: str = "x"


class Color(Enum):
    RED = 1
    GREEN = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Mode(StrEnum):
    A = "a"
    B = "b"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


class Shape(ABC):
    @abstractmethod
    def area(self) -> float: ...


class HasM(Protocol):
    def m(self, a: int = 1) -> int: ...


class Err(Exception):
    pass


LIMIT: Final[int] = 3
table: dict[str, int] = {"a": 1}


def fn(a: int, b: str = "x") -> int:
    return a


def none_fn(a: int) -> None:
    pass


def ident[T](a: T) -> T:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


def many(*args: int, **kwargs: int) -> int:
    return len(args)


class Bk[X = int]:
    def __init__(self, a: X | None = None) -> None:
        pass

class I00:
    def r0(self) -> int:
        return 1

class I01(I00):
    pass

class I02(I00):
    pass

class St(Iterable[int]):
    v: int = 1

    @property
    def r(self) -> int:
        return 1

class Kd(I01, I02, St):
    pass

class Kx(I01, I02):
    pass

class GM:
    def it(self) -> Iterator[int]:
        yield 1

class G4(ValueError, GM):
    pass

class X5(ValueError):
    def __radd__(self, o: ValueError) -> int:
        return 1

class T0(Protocol):
    def m(self, a: int = 1) -> int: ...

class T4(Protocol):
    def __lt__(self, o: T4) -> bool: ...

class U5:
    m: int = 1

class U6:
    m: Callable[[int], int] = fn

class U7:
    @property
    def m(self) -> int:
        return 1

@value_type
@dataclass
class Vz:
    a: vector[cython.int]

    def __getitem__(self, i: int) -> vector[cython.int]:
        return self.a

    def go(self) -> None:
        self[0].push_back(1)  # ERR a @value_type method cannot use 'self' through 'push_back()', which changes or exposes it: 'Vz' is a value, and its methods run on it read-only; copy it into a local first ('v = self') or return a new value instead

def t0[X: T0](a: X) -> int:
    return a.m()

def t4[X: T4](a: X) -> bool:
    return a < a

def en0(b: Enum, a: int = 1) -> str:
    return b.name

def en1[X: Enum](a: list[X]) -> int:
    return 1

def en2[T](a: T, b: Enum) -> str:
    return b.name

def td0[X](t: type[X], x: object) -> bool:
    return isinstance(x, t)

def tit[T](x: Iterator[T]) -> list[T]:
    return list(x)

def gl2[T](a: Iterable[T]) -> list[T]:
    return list(a)

def bk_call() -> None:
    y = Bk()

@__opaque_body__
def def_f16000020_a_a_a_minus_gt_int_return_t0_a_plus_a_zz[A](a: A) -> int:
    return t0(a) + a.zz

def return_t4_a_a_and_t4_xs_and_t4_a_1[T](a: T, xs: list[T]) -> bool:
    return t4((a, a)) and t4(xs) and t4((a, 1))

def td0_u_x_td0_t_x[T, U](u: type[U], x: object) -> None:
    td0(u, x)
    td0(T, x)


def en0_b_set_mode_a_en1_level_low_en2_a_c_1() -> None:
    en0(b=Mode.A)  # ERR argument of type 'Mode' (an StrEnum) cannot bind parameter 'b' of 'en0', declared 'Enum'
    en1([Level.LOW])  # ERR argument of type 'Level' (an IntEnum) cannot bind 'en1', declared 'Enum'
    en2("a", C(1))  # ERR argument of type 'C' cannot bind parameter 'b' of 'en2', declared 'Enum': only a class declared 'class X(Enum)' is accepted here


def t4_d_t4_b(b: cython.pointer[cython.int], d: cython.bint) -> None:
    t4(d)
    t4(b)  # ERR type argument 'pointer' does not satisfy the bound 'T4' of type parameter 'X' of 't4': it has no '__lt__'


def kx_1_print_x_r(x: Kd) -> None:
    Kx(1)  # ERR 'Kx()' takes no arguments: neither 'Kx' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'Kx()'
    print(x.r)


def w_set_color_set_set_color_tit_missing_for_q_in_1_y2_list(a: list[int]) -> None:
    w: set[Color] = set(Color)
    tit((missing for q in [1]))  # ERR incompatible type: 'list' is not assignable to '_Iterator[T]'  # ERR name 'missing' is not defined
    y2: list[float] = gl2(gen(1))
    y5: list[Callable] = [fn, none_fn]  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'Callable'  # ERR incompatible type: 'Callable[[int], None]' is not assignable to 'Callable'


def t0_a_z_c_set_a_f_lt_f[J1: MissingBound, N1: (int, object)](a: J1, f: N1) -> None:
    t0(a)
    z: C = a
    f < f  # ERR '__lt__' is not available on every type in the constraint set of 'N1' (int, object)


def x_set_1(x: None) -> None:
    x = 1  # ERR incompatible type: 'int' is not assignable to 'None'


def lambda_r_r_for_q_in_1() -> None:
    y = {(lambda r: r) for q in [1]}  # ERR cannot infer the type of a lambda inside a set literal -- annotate the variable with its element types, e.g. 'x: list[Callable[[int], int]] = [lambda n: n + 1]'


def n1_lambda_r_r_for_q_in_1() -> None:
    y = {1: (lambda r: r) for q in [1]}  # ERR cannot infer the type of a lambda inside a dict literal -- annotate the variable with its element types, e.g. 'x: list[Callable[[int], int]] = [lambda n: n + 1]'


def g_set_lambda_q_q_z_g_a() -> None:
    g = lambda q: [q, z]  # ERR name 'z' is not defined
    g("a")


def try_pass_except_box_as_e() -> None:
    try:
        pass
    except Box as e:  # ERR an 'except' clause may only name an exception class (exceptions.md §2)
        print(e)


def __main__() -> int:
    return 0
