# Arithmetic and augmented operators, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


def fn_fn() -> None:
    fn -= fn  # ERR 'fn' is no variable here: '-=' reads it before it assigns it


def a_add_gen_2() -> None:
    y = "a" + gen(2)  # ERR unsupported operand types for '+': 'str' and 'Generator[int]'


def x_x_bool(x: bool) -> None:
    x -= x  # ERR incompatible type: 'int' is not assignable to 'bool'


def x_x_vector_int(x: vector[int]) -> None:
    x -= x  # ERR no matching operator overload for 'vector - vector': neither operand defines a compatible '__sub__'/'__rsub__'


def a_add_x_b[B: C](x: B) -> None:
    y = "a" + x  # ERR '__add__' is not available on type parameter 'B': its bound 'C' does not declare it


def invert_x_cython_double(x: cython.double) -> None:
    y = ~x  # ERR bad operand type for unary ~: 'cython.double' defines no '__invert__'


def x_x_cython_double(x: cython.double) -> None:
    x |= x  # ERR no matching operator overload for 'double | double': neither operand defines a compatible '__or__'/'__ror__'


def a_add_x_cython_pointer_cython_int(x: cython.pointer[cython.int]) -> None:
    y = "a" + x  # ERR unsupported pointer arithmetic 'str' + 'cython.pointer[cython.int]': a pointer is only added to or subtracted from an integer, or subtracted from a


def add_int() -> None:
    y = +int  # ERR bad operand type for unary +: 'type' defines no '__pos__'


def invert_x_t[T](x: T) -> None:
    y = ~x


def invert_x_float(x: float) -> None:
    y = ~x  # ERR bad operand type for unary ~: 'float' defines no '__invert__'


def invert_x_mode(x: Mode) -> None:
    y = ~x  # ERR bad operand type for unary ~: 'Mode' defines no '__invert__'


def x_x_object(x: object) -> None:
    x -= x  # ERR no matching operator overload for 'object - object': neither operand defines a compatible '__sub__'/'__rsub__'


def x_matmul_x_vector_int(x: vector[int]) -> None:
    y = x @ x  # ERR no matching operator overload for 'vector @ vector': neither operand defines a compatible '__matmul__'/'__rmatmul__'


def x_x_cython_pointer_cython_int(x: cython.pointer[cython.int]) -> None:
    x -= x  # ERR incompatible type: 'cython.size_t' is not assignable to 'cython.pointer[cython.int]'


def p_q_bool_q_bool(p: bool, q: bool) -> None:
    y = p << q


def p_q_float_q_cython_int(p: float, q: cython.int) -> None:
    y = p << q  # ERR no matching operator overload for 'float << int': neither operand defines a compatible '__lshift__'/'__rlshift__'


def p_q_cython_ulonglong_q_int_none(p: cython.ulonglong, q: int | None) -> None:
    p += q  # ERR no matching operator overload for 'ulonglong + int': neither operand defines a compatible '__add__'/'__radd__'


def n1_1_5() -> None:
    y = 1 // 1.5


def limit_mul() -> None:
    y = LIMIT * ()  # ERR no matching operator overload for 'int * tuple': neither operand defines a compatible '__mul__'/'__rmul__'


def limit_mul_1_a() -> None:
    y = LIMIT * (1, "a")


def p_q_float_q_cython_double(p: float, q: cython.double) -> None:
    y = p << q  # ERR no matching operator overload for 'float << double': neither operand defines a compatible '__lshift__'/'__rlshift__'


def p_q_cython_ulonglong_q_vector_int(p: cython.ulonglong, q: vector[int]) -> None:
    p += q  # ERR no matching operator overload for 'ulonglong + vector': neither operand defines a compatible '__add__'/'__radd__'


def big_div_q_cython_int(q: cython.int) -> None:
    y = 99999999999999999999 / q  # ERR integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t'


def p_q_cython_ulonglong_q_cython_double(p: cython.ulonglong, q: cython.double) -> None:
    p += q


def p_or_q_cython_ulonglong_q_cython_double(p: cython.ulonglong, q: cython.double) -> None:
    y = p | q  # ERR no matching operator overload for 'ulonglong | double': neither operand defines a compatible '__or__'/'__ror__'


def p_q_t_none_q_cython_pointer_cython_int[T](p: T | None, q: cython.pointer[cython.int]) -> None:
    p += q  # ERR cannot apply operator '+' to a possibly-None value of type 'T | None': narrow it first  # ERR unsupported pointer arithmetic 'T' + 'cython.pointer[cython.int]': a pointer is only added to or subtracted from an integer, or subtracted from a


def p_q_cython_ulonglong_q_cython_pointer_cython_int(p: cython.ulonglong, q: cython.pointer[cython.int]) -> None:
    p += q  # ERR incompatible type: 'cython.pointer[cython.int]' is not assignable to 'cython.ulonglong'


def __main__() -> int:
    return 0
