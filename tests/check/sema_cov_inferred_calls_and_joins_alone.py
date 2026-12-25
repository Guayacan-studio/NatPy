# Inferred type arguments against a slot, joined tuples, descriptors, in a module without other errors: each line's exact diagnostics (testing.md §4)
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


class I2:
    def __iadd__(self, o: int) -> I2:
        return self


class I3(I2):
    def __iadd__(self, o: int) -> I2:
        return self


class EArgs(ValueError):
    args: int


class EProp(ValueError):
    @property
    def args(self) -> int:
        return 1


class EMeth(ValueError):
    def args(self) -> int:
        return 1


class HasProp:
    @property
    def pr(self) -> int:
        return 1


class EMix(ValueError, HasProp):
    pass


def tw[T](a: T) -> tuple[T, T]:
    return (a, a)


def td2[X](t: type[X]) -> None:
    pass


def none_fn_if_isinstance_a1_int_else_fn_as_callable_int_int(a1: int) -> None:
    y: Callable[[int], int | None] = none_fn if isinstance(a1, int) else fn  # ERR the type of this expression is not known: it applies an operation its operands do not have


def __main__() -> int:
    return 0
