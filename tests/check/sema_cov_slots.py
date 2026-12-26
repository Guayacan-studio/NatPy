# Annotated variables, returns and yields, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


class Sup:
    pass


class Low(Sup):
    pass


class OrdersInts(Protocol):
    @abstractmethod
    def __lt__(self, o: int) -> bool: ...


class OnlyAbove:
    def __gt__(self, o: int) -> bool:
        return True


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


def as_type_at_c_set_c_1() -> None:
    y: type[C] = C(1).m  # ERR incompatible type: 'Callable[[int], int]' is not assignable to 'type[C]'


def as_iterator_at_int_set_x_range(x: range) -> None:
    y: Iterator[int] = x  # ERR incompatible type: 'range' is not assignable to '_Iterator[int]'


def as_cython_int_set_big() -> None:
    y: cython.int = 99999999999999999999  # ERR integer literal 99999999999999999999 is out of range for 'cython.int'; write a value it holds, or cython.cast() to wrap it explicitly


def as_t_set_gen_2[T]() -> None:
    y: T = gen(2)  # ERR incompatible type: 'Generator[int]' is not assignable to 'T'


def as_exception_set_int() -> None:
    y: Exception = int  # ERR incompatible type: 'type' is not assignable to 'Exception'


def as_t_set_x_t_none[T](x: T | None) -> None:
    y: T = x  # ERR value may be None: 'T | None' assigned to a non-nullable target of type 'T'


def as_level_set_x_b[B: C](x: B) -> None:
    y: Level = x  # ERR incompatible type: 'B' is not assignable to 'Level'


def as_tuple_at_float_object_set_c() -> None:
    y: tuple[float, object] = C(1).m  # ERR incompatible type: 'Callable[[int], int]' is not assignable to 'tuple[float, object]'


def as_tuple_at_float_object_set_x_tuple_int_str(x: tuple[int, str]) -> None:
    y: tuple[float, object] = x


def as_final_set_list() -> None:
    y: Final = list  # ERR cannot infer the type of bare 'Final' variable 'y' from its initializer


def as_type_at_c_set_int() -> None:
    y: type[C] = int  # ERR incompatible type: 'type' is not assignable to 'type[C]'


def as_final_set_gen_2() -> None:
    y: Final = gen(2)  # ERR cannot infer the type of bare 'Final' variable 'y' from its initializer


def as_t_set_x_range[T](x: range) -> None:
    y: T = x  # ERR incompatible type: 'range' is not assignable to 'T'


def as_exception_set_c_1_m() -> None:
    y: Exception = C(1).m  # ERR incompatible type: 'Callable[[int], int]' is not assignable to 'Exception'


def as_iterator_at_int_set_box() -> None:
    y: Iterator[int] = Box  # ERR incompatible type: 'type[Box]' is not assignable to '_Iterator[int]'


def as_dict_at_str_float_set_table() -> None:
    y: dict[str, float] = table  # ERR cannot convert 'dict[str, int]' to 'dict[str, float]': type parameter 'V' of 'dict' is invariant: 'int' does not exactly match 'float'


def as_iterable_at_float_set_x_range(x: range) -> None:
    y: Iterable[float] = x  # ERR 'range' has '__iter__' but does not derive 'Iterable[...]'


def as_iterator_at_int_set_x_box_int(x: Box[int]) -> None:
    y: Iterator[int] = x  # ERR incompatible type: 'Box[int]' is not assignable to '_Iterator[int]'


def yield_x_tuple_int_str(x: tuple[int, str]) -> Iterator[int]:
    yield x  # ERR incompatible type: 'tuple[int, str]' is not assignable to 'int'


def as_callable_object_set_lambda_fn() -> None:
    y: Callable[[], object] = lambda: fn  # ERR a function or lambda has no type of its own to be an 'object': give it to a 'Callable'-annotated variable first


def as_cython_double_set_big() -> None:
    y: cython.double = 99999999999999999999


def as_callable_t_callable_int_none_set_callable_callable_int_none_t_z_callable_t_callable_int_none[T](x: Callable[[Callable[[int], None]], T], z: Callable[[T], Callable[[int], None]]) -> None:
    y: Callable[[T], Callable[[int], None]] = x  # ERR cannot convert 'Callable[[Callable[[int], None]], T]' to 'Callable[[T], Callable[[int], None]]': its result: 'T' has no nominal path to
    y = z
    y = lambda q: q  # ERR incompatible type: 'T' is not assignable to 'Callable[[int], None]'


def as_box_at_mode_set_box_x_box_exception(x: Box[Exception]) -> Box[Mode]:
    y: Box[Mode] = Box(x.get())  # ERR cannot convert 'Box[Exception]' to 'Box[Mode]': type parameter 'T' of 'Box' is invariant: 'Exception' does not exactly match 'Mode'
    return x  # ERR cannot convert 'Box[Exception]' to 'Box[Mode]': type parameter 'T' of 'Box' is invariant: 'Exception' does not exactly match 'Mode'


def as_tuple_at_tuple_at_float_object_tuple_tuple_int_str_none_tuple_int_str_none(x: tuple[tuple[int, str] | None, tuple[int, str] | None]) -> None:
    y: tuple[tuple[float, object], tuple[float, object]] = x  # ERR incompatible type: 'tuple[tuple[int, str] | None, tuple[int, str] | None]' is not assignable to 'tuple[tuple[float, object], tuple[float, object]]'
    z: tuple[tuple[float, object], ...] = x  # ERR tuple element of type 'tuple[int, str]' does not fit the '_VarTuple[tuple[float, object]]' it is passed as


def as_box_at_type_at_d_set_box_exception(x: Box[Exception]) -> Box[type[D]]:
    y: Box[type[D]] = Box(x.get())  # ERR cannot convert 'Box[Exception]' to 'Box[type[D]]'
    return x  # ERR cannot convert 'Box[Exception]' to 'Box[type[D]]': type parameter 'T' of 'Box' is invariant: 'Exception' does not exactly match 'type[D]'


def as_callable_hasm_callable_int_none_set_callable_callable_int_none_hasm_z_callable_hasm_callable_int_none(x: Callable[[Callable[[int], None]], HasM], z: Callable[[HasM], Callable[[int], None]]) -> None:
    y: Callable[[HasM], Callable[[int], None]] = x  # ERR cannot convert 'Callable[[Callable[[int], None]], HasM]' to 'Callable[[HasM], Callable[[int], None]]': its result: 'HasM' has no nominal path to
    y = z
    y = lambda q: q  # ERR incompatible type: 'HasM' is not assignable to 'Callable[[int], None]'


def as_tuple_at_int_int_set_x_tuple_bool_bool(x: tuple[bool, bool]) -> None:
    y: tuple[int, int] = x
    z: tuple[int, ...] = x


def as_tuple_at_bool_bool_set_x_tuple_int_int(x: tuple[int, int]) -> None:
    y: tuple[bool, bool] = x  # ERR incompatible type: 'tuple[int, int]' is not assignable to 'tuple[bool, bool]'
    z: tuple[bool, ...] = x  # ERR tuple element of type 'int' does not fit the '_VarTuple[bool]' it is passed as


def as_tuple_at_d_d_set_x_tuple_array_float_array_float(x: tuple[array[float], array[float]]) -> None:
    y: tuple[D, D] = x  # ERR incompatible type: 'tuple[array[float], array[float]]' is not assignable to 'tuple[D, D]'
    z: tuple[D, ...] = x  # ERR tuple element of type 'array[float]' does not fit the '_VarTuple[D]' it is passed as


def as_tuple_at_t_or_none_t_tuple_dc_none_dc_none[T](x: tuple[DC | None, DC | None]) -> None:
    y: tuple[T | None, T | None] = x
    z: tuple[T | None, ...] = x  # ERR tuple element of type 'DC' does not fit the '_VarTuple[T | None]' it is passed as


def as_callable_d_box_at_object_set_callable_box_object_d_z_callable_d_box_object(x: Callable[[Box[object]], D], z: Callable[[D], Box[object]]) -> None:
    y: Callable[[D], Box[object]] = x  # ERR cannot convert 'Callable[[Box[object]], D]' to 'Callable[[D], Box[object]]': its result: 'D' has no nominal path to 'Box[object]'
    y = z
    y = lambda q: q  # ERR incompatible type: 'D' is not assignable to 'Box[object]'


def as_callable_exception_callable_int_none_set_callable_callable_int_none_exception_z_callable_exception_callable_int_none(x: Callable[[Callable[[int], None]], Exception], z: Callable[[Exception], Callable[[int], None]]) -> None:
    y: Callable[[Exception], Callable[[int], None]] = x  # ERR cannot convert 'Callable[[Callable[[int], None]], Exception]' to 'Callable[[Exception], Callable[[int], None]]': its result: 'Exception' has no
    y = z
    y = lambda q: q  # ERR incompatible type: 'Exception' is not assignable to 'Callable[[int], None]'


def lambda_with_too_few_parameters() -> None:
    y: Callable[[int, str], int] = lambda a: a  # ERR this lambda takes 1 parameter, but the 'Callable' it is used as is called with 2


def lambda_with_too_many_parameters() -> None:
    y: Callable[[], int] = lambda a: 1  # ERR this lambda takes 1 parameter, but the 'Callable' it is used as is called with 0


def lambda_with_other_parameters_than_the_function_beside_it() -> None:
    y = fn or (lambda a: a)  # ERR this lambda takes 1 parameter, but the 'Callable' it is used as is called with 2


def function_as_an_iterable_in_a_slot() -> None:
    x: list[object] = list(fn)  # ERR a function is not iterable


def __main__() -> int:
    return 0


def nullable_tuple_items(n: Box[int] | None, m: int | None) -> tuple[int, int]:
    t = (1, n)
    a: tuple[int, Box[int]] = t  # ERR incompatible type: 'tuple[int, Box[int] | None]' is not assignable to 'tuple[int, Box[int]]'
    b: tuple[int, object] = t  # ERR incompatible type: 'tuple[int, Box[int] | None]' is not assignable to 'tuple[int, object]'
    c: tuple[str, int, Box[int]] = ("a", *t)  # ERR incompatible type: 'tuple[str, int, Box[int] | None]' is not assignable to
    d: tuple[int, Box[int] | None] = t
    u = (m, 1)
    return u  # ERR incompatible type: 'tuple[int | None, int]' is not assignable to 'tuple[int, int]'


def first_of[T: Sequence[int]](x: T) -> int:
    return x[0]


def count_of[T: Sequence[Sup]](x: T) -> int:
    return len(x)


def count_all[T: Sequence[Sup]](x: list[T]) -> int:
    return len(x)


def passes_on[S: Sequence[Low]](x: S) -> int:
    return count_of(x)  # ERR type parameter 'S' does not satisfy the bound '_Sequence' of type parameter 'T' of 'count_of'


def below[T: OrdersInts](x: T | None = None) -> bool:
    return x is not None and x < 3


def bounds_of_values(lows: list[Low], nested: list[list[Low]]) -> None:
    first_of([1])
    first_of((1, 2))
    first_of(range(4))
    count_of(lows)
    first_of(("a",))  # ERR type argument 'tuple[str]' does not satisfy the bound '_Sequence' of type parameter 'T' of 'first_of'
    first_of(["a"])  # ERR type argument 'list[str]' does not satisfy the bound '_Sequence' of type parameter 'T' of 'first_of': type parameter 'T' of '_Sequence': 'str' does not convert to 'int'
    first_of[tuple[int, int]]((1, 2))  # ERR type argument 'tuple[int, int]' does not satisfy the bound '_Sequence' of type parameter 'T' of 'first_of': it becomes one only where
    first_of[range](range(4))  # ERR type argument 'range' does not satisfy the bound '_Sequence' of type parameter 'T' of 'first_of': it becomes one only where
    count_of[list[Low]](lows)  # ERR type argument 'list[Low]' does not satisfy the bound '_Sequence' of type parameter 'T' of 'count_of': it becomes one only where
    count_of(range(3))  # ERR type argument 'range' does not satisfy the bound '_Sequence' of type parameter 'T' of 'count_of'
    count_all(nested)  # ERR cannot convert 'list[list[Low]]' to 'list[_Sequence[Sup]]'
    below(OnlyAbove())  # ERR type argument 'OnlyAbove' does not satisfy the bound 'OrdersInts' of type parameter 'T' of 'below': it has no '__lt__'
    below()  # ERR type argument 'object' does not satisfy the bound 'OrdersInts' of type parameter 'T' of 'below': it has no '__lt__'


def firsts_of[K, V](xs: list[tuple[K, V]]) -> int:
    return len(xs)


def firsts_of_anything[S](x: S) -> int:
    return firsts_of(x)  # ERR incompatible type: 'S' is not assignable to 'list[tuple[K, V]]'
