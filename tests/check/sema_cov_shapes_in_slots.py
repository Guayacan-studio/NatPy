# Values of every shape in slots of every shape: each line's exact diagnostics (testing.md §4)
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


class E2[A, B]:
    a: A
    b: B

    def __init__(self, a: A, b: B) -> None:
        self.a = a
        self.b = b


class Src[T](Iterable[T]):
    def __init__(self, v: list[T]) -> None:
        self.v: list[T] = v  # ERR 'Src[T]' declares no field 'v' -- declare 'v: T' in the class body (classes-inheritance.md §4b)

    def __iter__(self) -> Iterator[T]:
        return iter(self.v)  # ERR cannot convert '_Iterator[T]' to '_Iterator[T]': type parameter 'T' of '_Iterator': 'T' does not convert to 'T'  # ERR 'Src[T]' object has no attribute 'v'


class Gen2(Box[int]):
    pass


def pick[T](a: T | None, b: T) -> T:
    return b


def wrap[T](a: T) -> list[T]:
    return [a]


def pairs[K, W](a: K, b: W) -> dict[K, W]:
    return {a: b}


def maybe(n: int) -> int | None:
    return n


def lst() -> list[int]:
    return [1]


def kwo(a: int, *, k: int) -> int:
    return a


def kwd(a: int, b: int = 2, *, k: int = 1) -> int:
    return a


def none_fn2(a: int, b: str = "x") -> None:
    pass


def list_1_2_as_list_level() -> None:
    y: list[Level] = list([(1, 2)])  # ERR cannot convert 'list[tuple[int, int]]' to 'list[Level]': type parameter 'T' of 'list' is invariant: 'tuple[int, int]' does not exactly match 'Level'


def list_x_for_x_in_1_as_list_level() -> None:
    y: list[Level] = list(x for x in [1])  # ERR cannot convert 'list[int]' to 'list[Level]': type parameter 'T' of 'list' is invariant: 'int' does not exactly match 'Level'


def list_ln_as_list_level(ln: list[int | None]) -> None:
    y: list[Level] = list(ln)  # ERR cannot convert 'list[int | None]' to 'list[Level]': type parameter 'T' of 'list' is invariant: 'int | None' does not exactly match 'Level'


def n0_star_missing_as_list_level() -> None:
    y: list[Level] = [0] * missing  # ERR name 'missing' is not defined


def n0_star_nn_as_list_level(nn: int | None) -> None:
    y: list[Level] = [0] * nn  # ERR cannot convert 'list[int]' to 'list[Level]': type parameter 'T' of 'list' is invariant: 'int' does not exactly match 'Level'  # ERR cannot apply operator '*' to a possibly-None value of type 'int | None': narrow it first ('if x is not None:' or 'assert x is not None')


def ident_1_as_list_level() -> None:
    y: list[Level] = ident([1])  # ERR cannot convert 'list[int]' to 'list[Level]': type parameter 'T' of 'list' is invariant: 'int' does not exactly match 'Level'


def set_gen_1_as_list_level() -> None:
    y: list[Level] = set(gen(1))  # ERR incompatible type: 'set[int]' is not assignable to 'list[Level]'


def max_1_2_as_list_level() -> None:
    y: list[Level] = max([1], [2])  # ERR cannot convert 'list[int]' to 'list[Level]': type parameter 'T' of 'list' is invariant: 'int' does not exactly match 'Level'


def nn_and_2_5_as_tuple_call(nn: int | None) -> None:
    y: tuple[()] = nn and 2.5  # ERR value may be None: 'object | None' assigned to a non-nullable target of type 'tuple' (narrow it with 'is not None' first, or declare the target nullable)  # ERR incompatible type: 'int' is not assignable to 'tuple'


def missing_or_1_as_tuple_call() -> None:
    y: tuple[()] = missing or 1  # ERR name 'missing' is not defined  # ERR incompatible type: 'int' is not assignable to 'tuple'


def ot2_or_1_2_as_tuple_call(ot2: tuple[int, int] | None) -> None:
    y: tuple[()] = ot2 or (1, 2)  # ERR incompatible type: 'tuple[int, int]' is not assignable to 'tuple'


def none_fn_1_or_1_as_tuple_call() -> None:
    y: tuple[()] = none_fn(1) or 1  # ERR incompatible type: 'int' is not assignable to 'tuple'


def gen_1_if_c_else_empty_list_as_tuple_call(c: bool) -> None:
    y: tuple[()] = gen(1) if c else []  # ERR incompatible type: a generator of 'int' is not assignable to 'tuple' (a generator is only an Iterable)


def n1_2_if_c_else_none_as_sequence_float(c: bool) -> None:
    y: Sequence[float] = (1, 2) if c else None  # ERR value may be None: 'tuple[int, int] | None' assigned to a non-nullable target of type '_Sequence[float]' (narrow it with 'is not None' first, or declare the target nullable)


def star_1_none_as_sequence_float() -> None:
    y: Sequence[float] = [*(1, None)]  # ERR incompatible type: a possibly-None element in a '_Sequence[float]' whose element type is not nullable


def gen_1_if_c_else_empty_list_as_sequence_float(c: bool) -> None:
    y: Sequence[float] = gen(1) if c else []  # ERR incompatible type: a generator of 'int' is not assignable to '_Sequence[float]' (a generator is only an Iterable)


def none_fn_if_c_else_none_as_sequence_float(c: bool) -> None:
    y: Sequence[float] = none_fn if c else None  # ERR the branches are callables of different signatures ('Callable[[int], None]' and 'None') with no common Callable type -- annotate the target with a Callable type both fit


def kwd_as_callable_empty_list_int() -> None:
    y: Callable[[], int] = kwd  # ERR cannot convert 'Callable[[int, int], int]' to 'Callable[[], int]': 'kwd' takes 3 parameters, the slot passes 0


def list_ln_as_list_object_or_none(ln: list[int | None]) -> None:
    y: list[object | None] = list(ln)


def list_1_2_as_list_tuple_float_float() -> None:
    y: list[tuple[float, float]] = list([(1, 2)])


def star_1_none_as_list_uint8_t() -> None:
    y: list[uint8_t] = [*(1, None)]  # ERR incompatible type: a possibly-None element in a 'list[cython.libc.stdint.uint8_t]' whose element type is not nullable


def ot2_as_tuple_object_object(ot2: tuple[int, int] | None) -> None:
    y: tuple[object, object] = ot2  # ERR value may be None: 'tuple[int, int] | None' assigned to a non-nullable target of type 'tuple[object, object]' (narrow it with 'is not None' first, or declare the target nullable)


def none_fn_1_if_c_else_none_fn_2_as_t_or_none[T](c: bool) -> None:
    y: T | None = none_fn(1) if c else none_fn(2)


def takes_c_v_callable_t_t[T](v: Callable[[T], T]) -> None:
    pass


def takes_c_v_callable_t_t_2[T](v: Callable[[T], T]) -> None:
    pass


def a21043001_pick() -> None:
    takes_c_v_callable_t_t_2(pick)  # ERR cannot infer the argument type for the generic function 'pick' passed as a value here -- pass an explicitly typed callable instead, e.g. a lambda with the surrounding call's element type known


def takes_c_v_callable_t_t_3[T](v: Callable[[T], T]) -> None:
    pass


def a21042771_a_fn() -> None:
    takes_c_v_callable_t_t_3({"a": fn})  # ERR incompatible type: 'dict[str, Callable[[int, str], int]]' is not assignable to 'Callable[[T], T]'


def takes_c_v_list_t_none[T](v: list[T | None]) -> None:
    pass


def a21014055_wrap_none() -> None:
    takes_c_v_list_t_none(wrap(None))


def c1_zz_as_list_cython_int_or_none(c1: C) -> None:
    y: list[cython.int | None] = [c1.zz]  # ERR 'C' object has no attribute 'zz'


def k_c1_zz_as_dict_str_cython_uint(c1: C) -> None:
    y: dict[str, cython.uint] = {"k": c1.zz}  # ERR unresolved type 'uint' in module 'cython'  # ERR 'C' object has no attribute 'zz'


def a1_or_2_5_1_as_tuple_float_int(a1: int) -> None:
    y: tuple[float, int] = (a1 or 2.5, 1)


def __main__() -> int:
    return 0
