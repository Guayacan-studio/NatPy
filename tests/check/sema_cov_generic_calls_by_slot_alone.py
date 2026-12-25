# Generic calls, constructors and displays built for a slot, in a module without other errors: each line's exact diagnostics (testing.md §4)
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


class Bd[X: C]:
    def __init__(self, a: X | None = None) -> None:
        pass


class Bc[X: (int, str)]:
    def __init__(self, a: X | None = None) -> None:
        pass


def wrapbox[T](a: T) -> list[Box[T]]:
    return [Box(a)]


def wrap[T](a: T) -> list[T]:
    return [a]


def mkk[T](a: T, **k: T) -> list[T]:
    return [a]


def gl[T](a: Iterable[T]) -> list[T]:
    return list(a)


def lcb[T, U](a: T, f: Callable[[T], U]) -> list[U]:
    return [f(a)]


def ncb[T](a: T, f: Callable[[T], T | None]) -> list[T]:
    return [a]


def ncb2[T](f: Callable[[int], T | None]) -> T | None:
    return f(1)


def tv[T](x: tuple[T, ...]) -> T | None:
    return None


def tll[T](x: list[list[T]]) -> T | None:
    return None


def tvl[T](x: tuple[list[T], ...]) -> T | None:
    return None


def tb[T](x: Box[T]) -> T | None:
    return None


def kwf(**k: int) -> int:
    return 1


@overload
def ovn(a: int) -> None: ...
@overload
def ovn(a: str) -> None: ...
def ovn(a: object) -> None:
    pass


def gen_t[T](a: T) -> Iterator[T]:
    yield a


def mk[T](*a: T) -> list[T]:
    return list(a)


def tnn[T](a: T) -> dict[T, T | None]:
    return {a: a}


def tll_wrapbox_empty_list() -> None:
    y = tll(wrapbox([]))  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def tll_ncb_1_cn(cn: Callable[[int], None]) -> None:
    y = tll(ncb(1, cn))  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def tvl_tuple_1() -> None:
    y = tvl(tuple([1]))  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def tll_gen_1_star_1_2() -> None:
    y = tll((gen(1), *(1, 2)))  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def __main__() -> int:
    return 0
