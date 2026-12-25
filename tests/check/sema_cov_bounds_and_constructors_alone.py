# Bounds of type parameters, copies, final classes and constructors, in a module without other errors: each line's exact diagnostics (testing.md §4)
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


class T0(Protocol):
    def m(self, a: int = 1) -> int: ...


class T1(T0, Protocol):
    v: int


class T2(Protocol):
    @property
    def q(self) -> int: ...


class T3(Protocol):
    @property
    def q(self) -> int: ...
    @q.setter
    def q(self, v: int) -> None: ...


class T4(Protocol):
    def __lt__(self, o: T4) -> bool: ...


class T5(Protocol):
    pass


class T6(Protocol):
    def __str__(self) -> str: ...


class T7(Protocol):
    def __len__(self) -> int: ...


class T8(Protocol):
    def __eq__(self, o: object) -> bool: ...
    v: int


class T9(Protocol):
    def __init__(self) -> None: ...
    def upper(self) -> str: ...


class U1:
    q: int = 1


class U2:
    v: int = 1


class U4[X: T5]:
    pass


def t1[X: T1](a: X) -> int:
    return a.m()


def t2[X: T2](a: X) -> int:
    return a.q


def t3[X: T3](a: X) -> int:
    return a.q


def t4[X: T4](a: X) -> bool:
    return a < a


def t5[X: T5](a: X) -> None:
    pass


def t6[X: T6](a: X) -> str:
    return str(a)


def t7[X: T7](a: X) -> int:
    return len(a)


def t8[X: T8](a: X) -> None:
    pass


def t9[X: T9](a: X) -> str:
    return a.upper()


def tc[X: C](a: X) -> int:
    return a.x


def tf[X: StrEnum](a: X) -> str:
    return a.upper()


def tg[X: (int, str)](a: X) -> X:
    return a


def tj[X: C = C](a: list[X]) -> int:
    return 1


def tl(a: Enum) -> str:
    return a.name


def tm(a: IntEnum) -> int:
    return a


def tn(a: StrEnum) -> str:
    return a


class P1:
    x: int = 1


@dataclass
class P2:
    a: P1


@dataclass
class P3:
    a: list[int]
    n: list[P3]


@dataclass
class P4:
    a: list[P1]


@value_type
@dataclass
class P5:
    a: int
    t: tuple[int, str]


class Q0:
    def base(self, a: int) -> int:
        return a


@final
class Q1(Q0):
    def base(self, a: int) -> int:
        return a

    def t[T](self, a: T) -> int:
        return 1

    @staticmethod
    def s(a: C) -> int:
        return 1


@final
class Q2[T]:
    def own(self, a: C) -> int:
        return 1


@final
class Q3(Err):
    def own(self, a: C) -> int:
        return 1


@final
class Q4(ValueError):
    def own(self, a: C) -> int:
        return 1


class G0:
    def it(self) -> Iterator[int]:
        return iter([1])

    @classmethod
    def cg(cls) -> Iterator[int]:
        yield 1


class G1(G0):
    def it(self) -> Iterator[int]:
        yield 1


class G2(G1):
    def it(self) -> Iterator[int]:
        yield 3


class G3(ValueError):
    def it(self) -> Iterator[int]:
        yield 3


@dataclass(init=False)
class H0:
    a: int


@value_type
@dataclass
class W0:
    a: int


@value_type
@dataclass
class W1(W0):
    b: int


@value_type
@dataclass
class W2[T]:
    a: T


def f_str_call[E1: Enum](f: E1) -> None:
    y = f.__str__()  # ERR 'E1' object has no attribute '__str__'


def __main__() -> int:
    return 0
