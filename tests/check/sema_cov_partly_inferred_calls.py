# Partly inferred calls, defaults filled in ahead of an argument, variables among class names: each line's exact diagnostics (testing.md §4)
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


def el[T](a: list[T]) -> T:
    return a[0]

def dz[Z, X, Y = int](z: Z, x: X | None = None) -> dict[Z, X]:
    return {}

def t0[X: HasM](a: X) -> int:
    return a.m()

class EMeth(ValueError):
    def args(self) -> int:
        return 1

@value_type
@dataclass
class Sized[T]:
    n: int
    m: int = 0

def s0[T](y: T, x: Sized[T] = Sized(1) if LIMIT > 2 else Sized(2), z: int = 0) -> int:
    return x.n

def s1[T](y: T, x: Sized[T] = Sized(-True), z: int = 0) -> int:
    return x.n

def s2[T](y: T, x: Sized[T] = Sized(True), z: int = 0) -> int:
    return x.n

def s3[T](y: T, x: tuple[T, int] | None = (), z: int = 0) -> int:  # ERR incompatible type: 'tuple' is not assignable to 'tuple[T, int]'
    return z

frozenset: int = 1

def dz_1_as_dict_int_float() -> None:
    y: dict[int, float] = dz(1)

def f_set_em_args(em: EMeth) -> None:
    f = em.args


def print_isinstance_o_frozenset_str(o: object) -> None:
    print(isinstance(o, (frozenset, str)))  # ERR 'frozenset' is a variable here: isinstance()'s class tuple names its classes, so test a class held in a variable in a call of its own


def s1_1_z_set_2() -> None:
    s1(1, z=2)  # ERR unsupported default value expression: the default of parameter 'x' depends on a type parameter and is too complex to be filled in at this call -- pass the argument explicitly, or give the parameter a literal default


def t0_el_empty_list() -> None:
    t0(el([]))  # ERR type argument 'object' does not satisfy the bound 'HasM' of type parameter 'X' of 't0': it has no 'm'


def n1_if_isinstance_a1_int_else_none_1_if_c_else_a_none[T9](c: bool, a1: int, a: T9) -> None:
    y = (1 if isinstance(a1, int) else None, 1) if c else ("a", None)


def v_set_a1_if_c_else_half5_y_object_set_v_w_int_set_v(c: bool, a1: int) -> None:
    v = a1 if c else 0.5
    y: object = v
    w: int = v  # ERR incompatible type: 'object' is not assignable to 'int'


def s0_1_z_set_2() -> None:
    s0(1, z=2)  # ERR unsupported default value expression: the default of parameter 'x' depends on a type parameter and is too complex to be filled in at this call -- pass the argument explicitly, or give the parameter a literal default


def __main__() -> int:
    return 0
