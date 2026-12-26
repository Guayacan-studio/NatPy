# Values the checker gives no type: modules, generic classes and functions, operations no operand has, on operands of every kind: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import math
import os.path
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


def if_isinstance_ident_str_c_print_ident() -> None:
    if isinstance(ident, (str, C)):  # ERR 'ident' is generic, so as a value it needs the signature to use it at: annotate the target, e.g. 'f: Callable[[list[int]], int] = ident', or call it
        print(ident)


def cast_list_1() -> None:
    y = cast(list, 1)  # ERR 'list' is a generic class: as a type it needs its type arguments, e.g. 'list[int]'


def math_name() -> None:
    y = math.__name__  # ERR module 'math' has no attribute '__name__' in NatPy


def cast_c_list() -> None:
    y = cast(C, list)  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def type_box_eq_type_box() -> None:
    y = type(Box) == type(Box)


def cast_c_lambda_a_a() -> None:
    y = cast(C, (lambda a: a))  # ERR incompatible type: a function is not assignable to 'C'


def if_isinstance_list_list_print_list() -> None:
    if isinstance(list, list):  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'
        print(list)  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def if_type_math_is_box_print_math() -> None:
    if type(math) is Box:  # ERR 'math' is a module, not a value  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'
        print(math)  # ERR 'math' is a module, not a value


def if_type_p_is_box_print_p_box_int(p: Box[int]) -> None:
    if type(p) is Box:  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'
        print(p)


def list_filter_x_at_1_type_c(x: type[C]) -> None:
    y = list(filter(x, [1]))  # ERR incompatible type: 'type[C]' is not assignable to 'Callable[[int], bool]': a class value constructs nothing, only a class's own name does


def divmod_fn_2() -> None:
    y = divmod(fn, 2)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def list_filter_list_at_1() -> None:
    y = list(filter(list, [1]))  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def hash_list() -> None:
    y = hash(list)  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def pow_list_2() -> None:
    y = pow(list, 2)  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def print_list_sep_set_list() -> None:
    print(list, sep=list)  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def min_1_box_key_set_lambda_q() -> None:
    y = min(1, Box, key=lambda q: q)  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def divmod_p_fn_array_int(p: array[int]) -> None:
    y = divmod(p, fn)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def math_pi_d_c_int() -> None:
    y = math.pi(D, (C, int))  # ERR the type of this expression is not known: it applies an operation its operands do not have


def n1_lt_lambda_a_a_lt_3() -> None:
    y = 1 < (lambda a: a) < 3  # ERR a function is no operand of a comparison: call it, or compare it with '=='


def n1_in_box() -> None:
    y = 1 in Box  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def list_or_at() -> None:
    y = list or []  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def box_if_limit_gt_1_else_1() -> None:
    y = Box if LIMIT > 1 else 1  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def none_eq_list() -> None:
    y = None == list


def list_if_list_else_list() -> None:
    y = list if list else list  # ERR the type of this expression is not known: it applies an operation its operands do not have


def lambda_a_a_eq_q_c(q: C) -> None:
    y = (lambda a: a) == q  # ERR a function compares only with a function or None: call it to compare its result


def p_eq_fn_iterable_int(p: Iterable[int]) -> None:
    y = p == fn  # ERR a function compares only with a function or None: call it to compare its result


def box_if_limit_gt_1_else_fn() -> None:
    y = Box if LIMIT > 1 else fn  # ERR the type of this expression is not known: it applies an operation its operands do not have


def box_in_at() -> None:
    y = Box in []  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def box_in_ab() -> None:
    y = Box in "ab"  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def int_eq_q_callable_int_int(q: Callable[[int], int]) -> None:
    y = int == q  # ERR a function compares only with a function or None: call it to compare its result


def box_if_limit_gt_1_else_q_object(q: object) -> None:
    y = Box if LIMIT > 1 else q  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def lambda_a_a_if_limit_gt_1() -> None:
    y = (lambda a: a) if LIMIT > 1 else Box  # ERR the type of this expression is not known: it applies an operation its operands do not have


def p_eq_q_callable_int_int_none_q_rich(p: Callable[[int], int] | None, q: Rich) -> None:
    y = p == q  # ERR a function compares only with a function or None: call it to compare its result


def empty() -> None:
    y = [*[]]  # ERR cannot infer the type of this expression: nothing says what its elements are


def fn_at_0_1_set_at_1() -> None:
    fn[0:1] = [1]  # ERR the type of this expression is not known: it applies an operation its operands do not have


def at_none_mul_2_add_at_lambda() -> None:
    y = [None] * 2 + [(lambda a: a)]  # ERR incompatible type: a function is not assignable to '_NoneType'


def list_1() -> None:
    y = {list: 1}  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def box_items_set_at() -> None:
    Box.items = []  # ERR the type of this expression is not known: it applies an operation its operands do not have


def add_at_box() -> None:
    y = [[]] + [Box]  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def or_a_1_2() -> None:
    y = {} | {"a": 1}  # ERR cannot infer the type of this expression: nothing says what its elements are


def as_type_at_c_set_list() -> None:
    y: type[C] = list  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def del_math_at_a() -> None:
    del math["a"]  # ERR 'math' is a module, not a value


def math_at_0_1() -> None:
    y = math[0, 1]  # ERR 'math' is a module, not a value


def abc_at_box() -> None:
    y = "abc"[Box:]  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def p_at_fn_cython_int(p: cython.int) -> None:
    y = p[fn]  # ERR 'cython.int' object is not subscriptable


def p_at_q_cython_int_q_t[T](p: cython.int, q: T) -> None:
    y = p[q]  # ERR 'cython.int' object is not subscriptable


def p_at_q_cython_int_q_cython_int(p: cython.int, q: cython.int) -> None:
    y = p[q]  # ERR 'cython.int' object is not subscriptable


def add_list() -> None:
    y = +list  # ERR the type of this expression is not known: it applies an operation its operands do not have


def p_fn_cython_ulonglong(p: cython.ulonglong) -> None:
    p += fn  # ERR a function is no operand of '+': call it, or compare it with '=='


def gen_2_sort_key_set_lambda_q() -> None:
    y = gen(2).sort(key=lambda q: q)  # ERR 'Generator[int]' object has no attribute 'sort'


def x_a_set_1_tuple_int_str(x: tuple[int, str]) -> None:
    y = x(a=1)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def x_sort_key_set_lambda_q_q_cython_int(x: cython.int) -> None:
    y = x.sort(key=lambda q: q)  # ERR 'cython.int' object has no attribute 'sort'


def many_mul_box() -> None:
    y = many(*Box)  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def x_a_b[B: C](x: B) -> None:
    y = x.a  # ERR 'B' object has no attribute 'a'


def super_m_box() -> None:
    y = super().m(Box)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def x_a_set_1_cython_int(x: cython.int) -> None:
    y = x(a=1)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def a_set_b_set_list() -> None:
    a = b = list  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def gen_2_a_set_1() -> None:
    y = gen(2)(a=1)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def color_list() -> None:
    y = Color(list)  # ERR 'list' is a generic class: as a value it needs its type arguments, e.g. 'list[int]'


def x_a_set_1_t[T](x: T) -> None:
    y = x(a=1)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def lambda_ident() -> None:
    y = lambda: ident  # ERR 'ident' is generic, so as a value it needs the signature to use it at: annotate the target, e.g. 'f: Callable[[list[int]], int] = ident', or call it


def cython_address_box() -> None:
    y = cython.address(Box)  # ERR 'Box' is a generic class: as a value it needs its type arguments, e.g. 'Box[int]'


def raise_err_from_lambda_a_a() -> None:
    raise Err() from (lambda a: a)  # ERR a function is no operand of 'raise': call it, or compare it with '=='


def x_sort_key_set_lambda_q_q_b[B: C](x: B) -> None:
    y = x.sort(key=lambda q: q)  # ERR 'B' object has no attribute 'sort'


def x_str_object(x: object) -> None:
    y = x.__str__  # ERR 'object' object has no attribute '__str__'


def module_called() -> None:
    y = os.path(1)  # ERR 'os.path' is a module, which cannot be called


class SuperAsValue(C):
    def as_value(self, xs: list[int]) -> None:
        a = super()  # ERR 'super()' is no value: it only stands before the '.' of a method or property it reaches
        xs[super()]  # ERR 'super()' is no value: it only stands before the '.' of a method or property it reaches
        b = [super()]  # ERR 'super()' is no value: it only stands before the '.' of a method or property it reaches
        print(super())  # ERR 'super()' is no value: it only stands before the '.' of a method or property it reaches
        if super():  # ERR 'super()' is no value: it only stands before the '.' of a method or property it reaches
            pass


def __main__() -> int:
    return 0
