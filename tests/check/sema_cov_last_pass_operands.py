# What the last pass reports in a module without other errors: functions, classes and modules as operands: each line's exact diagnostics (testing.md §4)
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


def math_call() -> None:
    y = math()  # ERR 'math' is a module, which cannot be called


def n1_fn() -> None:
    y = [1][fn:]  # ERR a function is no operand of '[]': call it, or compare it with '=='


def pick2_1_pick2() -> None:
    y = pick2([1])[pick2]  # ERR a function is no operand of '[]': call it, or compare it with '=='


def xs_lambda_q_q(xs: list[int]) -> None:
    y = xs[lambda q: q]  # ERR a function is no operand of '[]': call it, or compare it with '=='


def table_pick2() -> None:
    y = table[pick2]  # ERR a function is no operand of '[]': call it, or compare it with '=='


def lambda_q_q_eq_o(o: object) -> None:
    y = (lambda q: q) == o  # ERR a function compares only with a function or None: call it to compare its result


def o_ne_fn(o: object) -> None:
    y = o != fn  # ERR a function compares only with a function or None: call it to compare its result


def o_eq_lambda_1(o: object) -> None:
    y = o == (lambda: 1)  # ERR a function compares only with a function or None: call it to compare its result


def lambda_q_q_0() -> None:
    y = (lambda q: q)[0]  # ERR the type of this expression is not known: it applies an operation its operands do not have


def none_fn_1_x() -> None:
    y = none_fn(1).x  # ERR 'None' object has no attribute 'x'


def ident_lambda_q_q() -> None:
    y = ident(lambda q: q)  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def cast_box_o(o: object) -> None:
    y = cast(Box, o)  # ERR 'Box' is a generic class: as a type it needs its type arguments, e.g. 'Box[int]'


def n1_5_call() -> None:
    y = 1.5()  # ERR the type of this expression is not known: it applies an operation its operands do not have


def print_1_box() -> int:
    print([1][Box])  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def print_1_math() -> int:
    print([1][math])  # ERR 'math' is a module, not a value (modules.md §2)


def max_empty_list_empty_list_plus_1() -> int:
    y = max([], []) + [1]  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def print_lcn_lambda_q_none() -> int:
    print(lcn([lambda q: None]))  # ERR incompatible type: a function is not assignable to 'object'


def __main__() -> int:
    return 0
