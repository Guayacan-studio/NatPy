# Lambdas typed by their calls, `None` locals, native literals and C++ glue arguments: each line's exact diagnostics (testing.md §4)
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
from natpy import __emit_cpp__
import copy
import functools
from functools import partial, wraps, lru_cache
from typing import final, Any, Generic, NoReturn, overload, runtime_checkable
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


class MapSub(Mapping[str, int]):
    def __getitem__(self, k: str) -> int:
        return 1


def v_set_1_g_set_lambda_v_for_v_w_in_1_2() -> None:
    v = 1
    g = lambda: v
    for [v, w] in [(1, 2)]:  # ERR closures cannot mutate a captured outer variable -- NatPy closures capture by value: 'v' is reassigned after a closure already captured it
        print(v)


def def_inner_call_minus_gt_none_y_set_none_x_set_1() -> None:
    def inner() -> None:
        y = None
    x = 1


def v_set_1_g_set_lambda_v_for_w_v_u_in_1_2_3() -> None:
    v = 1
    g = lambda: v
    for (w, (v, u)) in [(1, (2, 3))]:
        print(v)


def x_set_none_x_set_gen_1() -> None:
    x = None
    x = gen(1)


def x_set_none_x_set_missing() -> None:
    x = None
    x = missing  # ERR name 'missing' is not defined


def x_set_none_x_set_none_fn_1() -> None:
    x = None
    x = none_fn(1)


def v_set_c_1_g_set_lambda_v_x_v_items_0_plus_set_1() -> None:
    v = C(1)
    g = lambda: v.x
    v.items[0] += 1


def v_set_c_1_g_set_lambda_v_x_for_v_x_in_1_2() -> None:
    v = C(1)
    g = lambda: v.x
    for v.x in [1, 2]:
        pass


def g_set_lambda_q_r_r_q_pow_a_1_g_a_1() -> None:
    g = lambda q, r: {r: q, **{"a": 1}}
    g("a", 1)


def g_set_lambda_q_q_g_empty_list() -> None:
    g = lambda q: [q]  # ERR the calls of this lambda give 'q' values of different types, so a display holding it has no element type: use a generic function (`def f[T](q: T)`) or a lambda per type
    g([])


def g_set_lambda_q_q_g_gen_1() -> None:
    g = lambda q: [q]  # ERR the calls of this lambda give 'q' values of different types, so a display holding it has no element type: use a generic function (`def f[T](q: T)`) or a lambda per type
    g(gen(1))


def g_set_lambda_q_q_g_none() -> None:
    g = lambda q: q
    g(None)


def g_set_lambda_q_q_g_a() -> None:
    g = lambda q: {q}
    g("a")


def g_set_lambda_q_q_g_x_for_x_in_1() -> None:
    g = lambda q: [q]  # ERR the calls of this lambda give 'q' values of different types, so a display holding it has no element type: use a generic function (`def f[T](q: T)`) or a lambda per type
    g(x for x in [1])


def minus_9223372036854775807_as_cython_long() -> None:
    y: cython.long = -9223372036854775807  # ERR integer literal -9223372036854775807 is out of range for 'cython.long' (32 bits, its width on Windows); write a value it holds, or cython.cast() to wrap it explicitly


def minus_100000000000000000000_as_cython_char() -> None:
    y: cython.char = -100000000000000000000  # ERR integer literal -100000000000000000000 is out of range for 'cython.char' (0 to 127, what a char holds on every target); write a value it holds, or cython.cast() to wrap it explicitly


def y17_set_1_plus_h(h: cython.int | None) -> None:
    y17 = 1 + h  # ERR cannot apply operator '+' to a possibly-None value of type 'cython.int | None': narrow it first ('if x is not None:' or 'assert x is not None')


def plus_1_as_cython_char() -> None:
    y: cython.char = +1


def n99999999999999999999_as_uint8_t() -> None:
    y: uint8_t = 99999999999999999999  # ERR integer literal 99999999999999999999 is out of range for 'cython.libc.stdint.uint8_t'; write a value it holds, or cython.cast() to wrap it explicitly


def minus_100000000000000000000_as_uint8_t() -> None:
    y: uint8_t = -100000000000000000000  # ERR integer literal -100000000000000000000 is out of range for 'cython.libc.stdint.uint8_t'; write a value it holds, or cython.cast() to wrap it explicitly


def minus_100000000000000000000_as_cython_long() -> None:
    y: cython.long = -100000000000000000000  # ERR integer literal -100000000000000000000 is out of range for 'cython.long' (32 bits, its width on Windows); write a value it holds, or cython.cast() to wrap it explicitly


def n9223372036854775808_as_cython_ulonglong() -> None:
    y: cython.ulonglong = 9223372036854775808


def n100000000000000000000_as_cython_ulonglong() -> None:
    y: cython.ulonglong = 100000000000000000000  # ERR integer literal 100000000000000000000 is out of range for 'cython.ulonglong'; write a value it holds, or cython.cast() to wrap it explicitly


def emit_cpp_void_a_a_set_a_emit_cpp_void_a_a_set_d_emit_cpp(a: list[int] | None, d: bytearray | None, e: array[int] | None, g: str | None) -> None:
    __emit_cpp__("(void)a;", a=a)  # ERR __emit_cpp__() argument 'a' may be None; narrow it before passing its buffer
    __emit_cpp__("(void)a;", a=d)  # ERR __emit_cpp__() argument 'a' may be None; narrow it before passing its buffer
    __emit_cpp__("(void)a;", a=e)  # ERR __emit_cpp__() argument 'a' may be None; narrow it before passing its buffer
    __emit_cpp__("(void)a;", a=g)


def emit_cpp_void_x_x_set_1() -> None:
    __emit_cpp__("(void)x;", x=[[1]])


def emit_cpp_void_x_x_set_list_call() -> None:
    __emit_cpp__("(void)x;", x=list())


def emit_cpp_void_x_x_set_missing() -> None:
    __emit_cpp__("(void)x;", x=missing)  # ERR name 'missing' is not defined


def print_half_format_c(c: bool) -> None:
    print("{0.}".format(c))


def print_0_empty_list_format_c(c: bool) -> None:
    print("{0[]}".format(c))


def print_0_a_format_1() -> None:
    print("{0[a".format(1))


def print_0_a_b_format_c(c: bool) -> None:
    print("{0[a]b}".format(c))


def star_none_1_missing() -> None:
    y = (*(None, 1), missing)  # ERR name 'missing' is not defined


def __main__() -> int:
    return 0
