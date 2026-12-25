# What the last pass reports in a module without other errors: functions, classes and modules as operands, in a module without other errors: each line's exact diagnostics (testing.md §4)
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
import typing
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


def pick2[T](a: list[T]) -> list[T]:
    return a


class Named:
    def nm(self) -> int:
        return 1


class PB(Named, Protocol):
    def q(self) -> int: ...


class PV(ValueError, Protocol):
    def q(self) -> int: ...


def tpv[X: PV](a: X) -> int:
    return a.q()


@final
class M2(ABC):
    @abstractmethod
    def ab(self) -> int: ...


class U7:
    @property
    def m(self) -> int:
        return 1


def quiet[X: HasM](a: X) -> int:
    return 4


klass: type = C


def fn1(a: int) -> int:
    return a + 1


class U5:
    m: int = 1


def lcn[T](fs: list[Callable[[int], T | None]]) -> int:
    return len(fs)


def o_object_set_c_1_print_quiet_u7_call() -> int:  # ERR missing return statement: 'o_object_set_c_1_print_quiet_u7_call' can reach the end of its body without returning a value
    o: object = C(1)
    print(quiet(U7()))


def d_dict_callable_int_int_int_set_fn1_2() -> int:  # ERR missing return statement: 'd_dict_callable_int_int_int_set_fn1_2' can reach the end of its body without returning a value
    d: dict[Callable[[int], int], int] = {fn1: 2}


def for_q_in_max_empty_list_empty_list_print_q() -> int:  # ERR missing return statement: 'for_q_in_max_empty_list_empty_list_print_q' can reach the end of its body without returning a value
    for q in max([], []):
        print(q)


def min_empty_dict_empty_dict_key_set_len() -> int:  # ERR missing return statement: 'min_empty_dict_empty_dict_key_set_len' can reach the end of its body without returning a value
    y = min([{}, {}], key=len)


def print_quiet_u5_call() -> int:  # ERR missing return statement: 'print_quiet_u5_call' can reach the end of its body without returning a value
    print(quiet(U5()))


def c_1_as_none() -> int:  # ERR missing return statement: 'c_1_as_none' can reach the end of its body without returning a value
    y: None = C(1)


def max_empty_list_empty_list_append_1() -> int:  # ERR missing return statement: 'max_empty_list_empty_list_append_1' can reach the end of its body without returning a value
    max([], []).append(1)


def __main__() -> int:
    return 0
