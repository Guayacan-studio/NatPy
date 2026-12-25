# Arguments of every kind against pairs of overloads: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
from collections.abc import Iterable, Iterator
from enum import Enum, IntEnum
from typing import Callable, ClassVar, overload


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


class Color(Enum):
    RED = 1
    GREEN = 2


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


@overload
def over_callable_int_int__or_int(a: Callable[[int], int]) -> int: ...
@overload
def over_callable_int_int__or_int(a: int) -> str: ...
def over_callable_int_int__or_int(a: object) -> object:
    raise ValueError("unused")


@overload
def over_all_callable_int_int__or_int(*a: Callable[[int], int]) -> int: ...
@overload
def over_all_callable_int_int__or_int(*a: int) -> str: ...
def over_all_callable_int_int__or_int(*a: object) -> object:
    raise ValueError("unused")


@overload
def over_named_callable_int_int__or_int(**a: Callable[[int], int]) -> int: ...
@overload
def over_named_callable_int_int__or_int(**a: int) -> str: ...
def over_named_callable_int_int__or_int(**a: object) -> object:
    raise ValueError("unused")


@overload
def over_tuple_int_str__or_tuple_str_c(a: tuple[int, str]) -> int: ...
@overload
def over_tuple_int_str__or_tuple_str_c(a: tuple[str, C]) -> str: ...
def over_tuple_int_str__or_tuple_str_c(a: object) -> object:
    raise ValueError("unused")


@overload
def over_named_tuple_int_str__or_tuple_str_c(**a: tuple[int, str]) -> int: ...
@overload
def over_named_tuple_int_str__or_tuple_str_c(**a: tuple[str, C]) -> str: ...
def over_named_tuple_int_str__or_tuple_str_c(**a: object) -> object:
    raise ValueError("unused")


@overload
def over_type_c__or_type_color(a: type[C]) -> int: ...
@overload
def over_type_c__or_type_color(a: type[Color]) -> str: ...
def over_type_c__or_type_color(a: object) -> object:
    raise ValueError("unused")


@overload
def over_tuple_int__or_int(a: tuple[int, ...]) -> int: ...
@overload
def over_tuple_int__or_int(a: int) -> str: ...
def over_tuple_int__or_int(a: object) -> object:
    raise ValueError("unused")


@overload
def over_iterator_int__or_iterable_object(a: Iterator[int]) -> int: ...
@overload
def over_iterator_int__or_iterable_object(a: Iterable[object]) -> str: ...
def over_iterator_int__or_iterable_object(a: object) -> object:
    raise ValueError("unused")


@overload
def over_bool_or_int(a: bool) -> int: ...
@overload
def over_bool_or_int(a: int) -> str: ...
def over_bool_or_int(a: object) -> object:
    raise ValueError("unused")


@overload
def over_named_bool_or_int(**a: bool) -> int: ...
@overload
def over_named_bool_or_int(**a: int) -> str: ...
def over_named_bool_or_int(**a: object) -> object:
    raise ValueError("unused")


def case_over_all_callable_int_int__or_int_1_spread_xs(xs: list[int]) -> None:
    y = over_all_callable_int_int__or_int(1, *xs)


def case_over_named_bool_or_int_z_ni(ni: cython.int) -> None:
    y = over_named_bool_or_int(z=ni)


def case_over_bool_or_int_level_low() -> None:
    y = over_bool_or_int(Level.LOW)


def case_over_iterator_int__or_iterable_object_a() -> None:
    y = over_iterator_int__or_iterable_object('a')


def case_over_callable_int_int__or_int_lambda_q_q() -> None:
    y = over_callable_int_int__or_int(lambda q: q)


def case_over_tuple_int_str__or_tuple_str_c_1_2() -> None:
    y = over_tuple_int_str__or_tuple_str_c((1, 2))  # ERR no @overload of 'over_tuple_int_str__or_tuple_str_c' accepts argument types (tuple[int, int])


def case_over_type_c__or_type_color_int() -> None:
    y = over_type_c__or_type_color(int)  # ERR no @overload of 'over_type_c__or_type_color' accepts argument types (type)


def case_over_named_callable_int_int__or_int_z_lambda_1() -> None:
    y = over_named_callable_int_int__or_int(z=lambda: 1)  # ERR no @overload of 'over_named_callable_int_int__or_int' accepts argument types (z=Callable[[], int])


def case_over_callable_int_int__or_int_ob(ob: Box[object]) -> None:
    y = over_callable_int_int__or_int(ob)  # ERR no @overload of 'over_callable_int_int__or_int' accepts argument types (Box[object])


def case_over_tuple_int_str__or_tuple_str_c() -> None:
    y = over_tuple_int_str__or_tuple_str_c(())  # ERR no @overload of 'over_tuple_int_str__or_tuple_str_c' accepts argument types (tuple)


def case_over_named_tuple_int_str__or_tuple_str_c_z() -> None:
    y = over_named_tuple_int_str__or_tuple_str_c(z={})  # ERR no @overload of 'over_named_tuple_int_str__or_tuple_str_c' accepts argument types (z=dict)


def case_over_tuple_int__or_int_1_a() -> None:
    y = over_tuple_int__or_int((1, 'a'))  # ERR tuple element of type 'str' does not fit the '_VarTuple[int]' it is passed as (tuple.md §6)


def __main__() -> int:
    return 0
