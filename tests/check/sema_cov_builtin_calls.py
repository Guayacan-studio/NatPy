# Calls of the builtins and of `math`, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


def sorted_at_1_2_key_set_x_b[B: C](x: B) -> None:
    y = sorted([1, 2], key=x)  # ERR incompatible type: 'B' is not assignable to 'Callable[[int], U]'


def sorted_key_set_len() -> None:
    y = sorted((), key=len)  # ERR len() argument must be a builtin container or a class defining '__len__'


def abs_missing() -> None:
    y = abs(missing)  # ERR name 'missing' is not defined  # ERR abs() argument must be a numeric primitive or a class defining '__abs__'


def max_box_1() -> None:
    y = max(Box, 1)  # ERR 'max()' arguments must all have the same type


def round_fn_1() -> None:
    y = round(fn, 1)  # ERR round() argument must be a numeric primitive or a class defining '__round__'


def sorted_1_key_set_len() -> None:
    y = sorted(1, key=len)  # ERR cannot infer the argument type for the builtin 'len' passed as a value here  # ERR incompatible type: 'int' is not assignable to '_Iterable[T]'


def next_int() -> None:
    y = next(int)  # ERR next()'s first argument must be an iterable/iterator with a known element type, not 'type'


def pow_fn_2() -> None:
    y = pow(fn, 2)  # ERR pow() takes numbers, not a function


def dict_1_a() -> None:
    y = dict((1, "a"))  # ERR incompatible type: 'int' is not assignable to 'tuple[K, V]'  # ERR cannot infer the type arguments of 'dict()'


def math_floor() -> None:
    y = math.floor(...)  # ERR math.floor() argument must be a numeric primitive or a class defining '__floor__', not 'str'


def for_q_in_reversed_x_err(x: Err) -> None:
    for q in reversed(x):  # ERR reversed() argument must be a builtin iterable or a class defining '__reversed__' or '__getitem__' + '__len__', not 'Err'
        pass


def print_int_sep_set_int() -> None:
    print(int, sep=int)  # ERR print() sep= must be 'str' or None, not 'type'


def len_x_t[T](x: T) -> None:
    y = len(x)  # ERR '__len__' is not available on type parameter 'T'


def pow_x_2_mode(x: Mode) -> None:
    y = pow(x, 2)  # ERR pow() takes numbers, not 'Mode'


def sorted_at_key_set_len() -> None:
    y = sorted([], key=len)  # ERR len() argument must be a builtin container or a class defining '__len__'


def min_1_x_key_set_lambda_q_cython_ulonglong(x: cython.ulonglong) -> None:
    y = min(1, x, key=lambda q: q)  # ERR '<' not supported between instances of 'object' and 'object': min() compares the results of its key, and 'object' has no '__lt__'


def int_box() -> None:
    y = int(Box)  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__'


def int_int_10() -> None:
    y = int(int, 10)  # ERR int() with an explicit base takes a non-nullable str and an int base


def dict_lambda_a_a() -> None:
    y = dict((lambda a: a))  # ERR cannot infer the type arguments of 'dict()'


def chr_at() -> None:
    y = chr([])  # ERR chr() argument must be an int


def ord_int() -> None:
    y = ord(int)  # ERR ord() argument must be a non-nullable str


def set_lambda_a_a() -> None:
    y = set((lambda a: a))  # ERR a function is not iterable


def bytes_x_cython_ulonglong(x: cython.ulonglong) -> None:
    y = bytes(x)  # ERR a 'cython.ulonglong' value may not fit 'int'; convert it with int(...), which raises OverflowError past 2**63 - 1


def range_call() -> None:
    y = range(...)  # ERR range() argument: 'str' is not assignable to 'int'


def int_x_mode(x: Mode) -> None:
    y = int(x)


def dict_x_mode(x: Mode) -> None:
    y = dict(x)  # ERR its items are no tuples  # ERR cannot infer the type arguments of 'dict()'


def for_q_in_reversed_ident() -> None:
    for q in reversed(ident):  # ERR incompatible type: 'function ident' is not assignable to '_Iterable[T]'
        pass


def list_filter_none_1_if_limit_gt() -> None:
    y = list(filter(None, (1 if LIMIT > 2 else None)))  # ERR cannot assign None to a value of type 'Callable': its type is not nullable here  # ERR argument may be None: 'int | None' passed to non-nullable parameter 'items' of type '_Iterable[T]'  # ERR incompatible type: 'int' is not assignable to '_Iterable[T]'


def int_1_2_3() -> None:
    y = int(1, 2, 3)  # ERR 'int()' with 3 positional arguments is not supported by NatPy


def math_format_1() -> None:
    y = math.format(1)  # ERR module 'math' has no attribute 'format'


def bytes_a_1() -> None:
    y = bytes({"a": 1})  # ERR no @overload of '__init__' accepts argument types


def abs_int() -> None:
    y = abs(int)  # ERR abs() argument must be a numeric primitive or a class defining '__abs__', not 'type'


def dict_none() -> None:
    y = dict(None)  # ERR cannot infer the type arguments of 'dict()'


def round_c_1() -> None:
    y = round(C, 1)  # ERR round() argument must be a numeric primitive or a class defining '__round__', not 'type[C]'


def list_filter_fn_at_1() -> None:
    y = list(filter(fn, [1]))  # ERR cannot convert 'Callable[[int], int]' to 'Callable[[int], bool]': its result: 'int' does not convert to 'bool'


def dict_at_q_for_q_in_at() -> None:
    y = dict([q for q in [1, 2]])  # ERR its items are no tuples  # ERR cannot infer the type arguments of 'dict()'


def sorted_at_1_2_key_set_box() -> None:
    y = sorted([1, 2], key=Box[int])


def math_floor_1_if_limit_gt_2() -> None:
    y = math.floor((1 if LIMIT > 2 else None))  # ERR argument may be None: 'int | None' passed to non-nullable parameter 'x' of type 'float'


def list_1_2() -> None:
    y = list(1)  # ERR 'int' object is not iterable


def list_call() -> None:
    y = list({})


def abs_call() -> None:
    y = abs(...)  # ERR abs() argument must be a numeric primitive or a class defining '__abs__', not 'str'


def chr_1_5() -> None:
    y = chr(1.5)  # ERR chr() argument must be an int


def id_none() -> None:
    y = id(None)  # ERR id() needs an object with identity


def set_none() -> None:
    y = set(None)  # ERR 'None' object is not iterable


def chr_list() -> None:
    y = chr(list)  # ERR chr() argument must be an int


def ord_list() -> None:
    y = ord(list)  # ERR ord() argument must be a non-nullable str


def pow_c_2() -> None:
    y = pow(C, 2)  # ERR pow() takes numbers, not 'type[C]'


def next_list() -> None:
    y = next(list)  # ERR next()'s first argument must be an iterable/iterator with a known element type


def int_color() -> None:
    y = int(Color)  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__', not 'type[Color]'


def bytes_box() -> None:
    y = bytes(Box)  # ERR incompatible type: 'type[Box]' is not assignable to 'int'


def id_c_1_m() -> None:
    y = id(C(1).m)  # ERR id() needs an object with identity


def set_c_1_m() -> None:
    y = set(C(1).m)  # ERR 'Callable[[int], int]' object is not iterable


def dict_gen_2() -> None:
    y = dict(gen(2))  # ERR incompatible type: a generator of 'int' is not assignable to '_Iterable[tuple[K, V]]'  # ERR cannot infer the type arguments of 'dict()'


def max_color_1() -> None:
    y = max(Color, 1)  # ERR 'max()' arguments must all have the same type


def int_list_10() -> None:
    y = int(list, 10)  # ERR int() with an explicit base takes a non-nullable str and an int base


def bytes_x_t[T](x: T) -> None:
    y = bytes(x)  # ERR no @overload of '__init__' accepts argument types


def bytes_1_a() -> None:
    y = bytes((1, "a"))  # ERR no @overload of '__init__' accepts argument types


def math_floor_int() -> None:
    y = math.floor(int)  # ERR math.floor() argument must be a numeric primitive or a class defining '__floor__', not 'type'


def bytes_x_mode(x: Mode) -> None:
    y = bytes(x)  # ERR no @overload of '__init__' accepts argument types


def float_x_mode(x: Mode) -> None:
    y = float(x)


def dict_x_range(x: range) -> None:
    y = dict(x)  # ERR its items are no tuples  # ERR cannot infer the type arguments of 'dict()'


def math_floor_list() -> None:
    y = math.floor(list)  # ERR incompatible type: 'type[list]' is not assignable to 'float'


def pow_x_2_t[T](x: T) -> None:
    y = pow(x, 2)


def round_x_1_err(x: Err) -> None:
    y = round(x, 1)  # ERR round() argument must be a numeric primitive or a class defining '__round__', not 'Err'


def divmod_gen_2_2() -> None:
    y = divmod(gen(2), 2)  # ERR unsupported operand types for 'divmod': 'Generator[int]' and 'int'


def int_x_v_none(x: V | None) -> None:
    y = int(x)  # ERR int() argument must be a numeric primitive, a non-nullable str, or a class defining '__int__', not 'V'


def pow_x_2_level(x: Level) -> None:
    y = pow(x, 2)


def dict_x_v_none(x: V | None) -> None:
    y = dict(x)  # ERR incompatible type: 'V' is not assignable to '_Iterable[tuple[K, V]]'  # ERR cannot infer the type arguments of 'dict()'


def max_x_1_v_none(x: V | None) -> None:
    y = max(x, 1)  # ERR 'max()' arguments must all have the same type


def pow_lambda_a_a_2() -> None:
    y = pow((lambda a: a), 2)  # ERR pow() takes numbers, not a function


def print_gen_2_sep_set_gen_2() -> None:
    print(gen(2), sep=gen(2))  # ERR print() sep= must be 'str' or None, not 'Generator[int]'


def list_filter_at_1() -> None:
    y = list(filter((), [1]))  # ERR incompatible type: 'tuple' is not assignable to 'Callable[[int], bool]'


def bytes_x_cython_double(x: cython.double) -> None:
    y = bytes(x)  # ERR no @overload of '__init__' accepts argument types


def round_x_1_cython_int(x: cython.int) -> None:
    y = round(x, 1)


def sorted_at_1_2_key_set_color() -> None:
    y = sorted([1, 2], key=Color)  # ERR '<' not supported between instances of 'Color' and 'Color': sorted() compares the results of its key


def list_filter_gen_2_at_1() -> None:
    y = list(filter(gen(2), [1]))  # ERR incompatible type: a generator of 'int' is not assignable to 'Callable[[int], bool]'


def list_filter_none_fn_at_1() -> None:
    y = list(filter(none_fn, [1]))  # ERR cannot convert 'Callable[[int], None]' to 'Callable[[int], bool]': its result: a '-> None' result is None, which the non-nullable 'bool' cannot hold


def list_filter_x_at_1_range(x: range) -> None:
    y = list(filter(x, [1]))  # ERR incompatible type: 'range' is not assignable to 'Callable[[int], bool]'


def min_1_1_5_key_set_lambda() -> None:
    y = min(1, 1.5, key=lambda q: q)


def chr_1_if_limit_gt_2_else() -> None:
    y = chr((1 if LIMIT > 2 else None))  # ERR cannot take the character of a possibly-None value of type 'int | None'


def ord_1_if_limit_gt_2_else() -> None:
    y = ord((1 if LIMIT > 2 else None))  # ERR ord() argument must be a non-nullable str


def set_1_if_limit_gt_2_else() -> None:
    y = set((1 if LIMIT > 2 else None))  # ERR cannot iterate over a possibly-None value of type 'int | None': narrow it first  # ERR 'int' object is not iterable


def range_1_if_limit_gt_2_else() -> None:
    y = range((1 if LIMIT > 2 else None))  # ERR cannot count over a possibly-None value of type 'int | None': narrow it first


def int_1_if_limit_gt_2_else() -> None:
    y = int((1 if LIMIT > 2 else None), 10)  # ERR int() with an explicit base takes a non-nullable str and an int base


def for_q_in_reversed_x_t[T](x: T) -> None:
    for q in reversed(x):  # ERR incompatible type: 'T' is not assignable to '_Iterable[T]'
        pass


def math_sqrt_1_if_limit_gt_2() -> None:
    y = math.sqrt((1 if LIMIT > 2 else None))  # ERR no @overload of 'sqrt' accepts argument types


def min_1_x_key_set_lambda_q_cython_int(x: cython.int) -> None:
    y = min(1, x, key=lambda q: q)


def min_1_x_key_set_lambda_q_t_none[T](x: T | None) -> None:
    y = min(1, x, key=lambda q: q)


def divmod_x_2_cython_pointer_cython_int(x: cython.pointer[cython.int]) -> None:
    y = divmod(x, 2)  # ERR unsupported pointer arithmetic 'cython.pointer[cython.int]' divmod 'int': a pointer is only added to or subtracted from an integer, or subtracted


def for_q_in_reversed_x_cython_int(x: cython.int) -> None:
    for q in reversed(x):  # ERR reversed() argument must be a builtin iterable or a class defining '__reversed__' or '__getitem__' + '__len__', not 'int'
        pass


def dict_at_w_set_at_1_box() -> None:
    y = dict([((w := [1]), Box)])  # ERR cannot infer the type arguments of 'dict()'


def pow_big_q_cython_ulonglong(q: cython.ulonglong) -> None:
    y = pow(99999999999999999999, q)  # ERR integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t'


def max_q_object(q: object) -> None:
    y = max({}, q)  # ERR 'max()' arguments must all have the same type


def pow_big_fn() -> None:
    y = pow(99999999999999999999, fn)  # ERR pow() takes numbers, not a function  # ERR integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t'


def divmod_p_q_cython_int_q_bool(p: cython.int, q: bool) -> None:
    y = divmod(p, q)


def divmod_p_q_array_int_q_cython_int(p: array[int], q: cython.int) -> None:
    y = divmod(p, q)  # ERR no matching operator overload for 'array // int': neither operand defines a compatible '__floordiv__'/'__rfloordiv__'


def max_q_mode(q: Mode) -> None:
    y = max({}, q)  # ERR 'max()' arguments must all have the same type


def max_q_set_int(q: set[int]) -> None:
    y = max({}, q)  # ERR 'max()' arguments must all have the same type


def max_q_int_none(q: int | None) -> None:
    y = max({}, q)  # ERR 'max()' arguments must all have the same type


def pow_big_q_bool(q: bool) -> None:
    y = pow(99999999999999999999, q)  # ERR integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t'


def pow_fn_at_1_at_2() -> None:
    y = pow(fn, [1], [2])  # ERR pow() with a modulus takes three int arguments


def round_c_c() -> None:
    y = round(C, C)  # ERR round() ndigits must be 'int', not 'type[C]'  # ERR round() argument must be a numeric primitive or a class defining '__round__', not 'type[C]'


def len_a_b() -> None:
    y = len("a", "b")  # ERR 'len()' with 2 positional arguments is not supported by NatPy


def sum_c_1_c_d_list() -> None:
    y = sum(C(1), (C, D, list))  # ERR incompatible type: 'C' is not assignable to '_Iterable[tuple]'  # ERR type argument 'tuple' is not a member of the constraint set of type parameter 'T' of 'sum'


def round_at_1_at_2_key_set() -> None:
    y = round([1], [2], key=lambda q: q)  # ERR 'round()' with 2 positional arguments and keyword arguments is not supported by NatPy


def sorted_call() -> None:
    y = sorted()  # ERR missing required argument 'items' of 'sorted'


def int_a_b() -> None:
    y = int("a", "b")  # ERR int() with an explicit base takes a non-nullable str and an int base


def round_1_x_set_1() -> None:
    y = round(1, x=1)  # ERR 'round()' with 1 positional argument and keyword arguments is not supported by NatPy


def dict_1_a_1() -> None:
    y = dict(1, **{"a": 1})  # ERR cannot spread '**' argument into '__init__': a call-site '**expr' spread can only be collected into a '**kwargs' parameter  # ERR cannot infer the type arguments of 'dict()'


def math_ceil_1_2() -> None:
    y = math.ceil(1, *[2])  # ERR cannot spread '*' argument into 'ceil': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time


def bytes_1_sep_set_end_set() -> None:
    y = bytes(1, sep="", end="")  # ERR no @overload of '__init__' accepts argument types


def hash_call() -> None:
    y = hash()  # ERR 'hash()' with 0 positional arguments is not supported by NatPy


def next_call() -> None:
    y = next()  # ERR 'next()' with 0 positional arguments is not supported by NatPy


def pow_x_set_1() -> None:
    y = pow(x=1)  # ERR 'pow()' with 0 positional arguments and keyword arguments is not supported by NatPy


def str_1_2() -> None:
    y = str(1, 2)  # ERR str() takes one argument; decode bytes with 'data.decode()'


def range_x_set_1() -> None:
    y = range(x=1)  # ERR unknown keyword argument 'x'; 'range' has no parameter of that name


def reversed_call() -> None:
    y = reversed()  # ERR missing required argument 'items' of 'reversed'


def abs_a_b() -> None:
    y = abs("a", "b")  # ERR 'abs()' with 2 positional arguments is not supported by NatPy


def int_1_x_set_1() -> None:
    y = int(1, x=1)  # ERR 'int()' with 1 positional argument and keyword arguments is not supported by NatPy


def id_a_b() -> None:
    y = id("a", "b")  # ERR 'id()' with 2 positional arguments is not supported by NatPy


def chr_a_b() -> None:
    y = chr("a", "b")  # ERR 'chr()' with 2 positional arguments is not supported by NatPy


def bool_a_b() -> None:
    y = bool("a", "b")  # ERR 'bool()' with 2 positional arguments is not supported by NatPy


def ord_a_b() -> None:
    y = ord("a", "b")  # ERR 'ord()' with 2 positional arguments is not supported by NatPy


def bytes_fn_at_1() -> None:
    y = bytes(fn, [1])  # ERR no @overload of '__init__' accepts argument types


def tuple_a_b() -> None:
    y = tuple("a", "b")  # ERR 'tuple()' with 2 positional arguments is not supported by NatPy


def round_c_c_d() -> None:
    y = round(C, (C, D))  # ERR round() ndigits must be 'int', not 'tuple[type[C], type[D]]'  # ERR round() argument must be a numeric primitive or a class defining '__round__', not 'type[C]'


def abs_1_a_1() -> None:
    y = abs(1, **{"a": 1})  # ERR 'abs()' with 1 positional argument and keyword arguments is not supported by NatPy


def id_1_a_1() -> None:
    y = id(1, **{"a": 1})  # ERR 'id()' with 1 positional argument and keyword arguments is not supported by NatPy


def chr_1_a_1() -> None:
    y = chr(1, **{"a": 1})  # ERR 'chr()' with 1 positional argument and keyword arguments is not supported by NatPy


def tuple_a_1() -> None:
    y = tuple(**{"a": 1})  # ERR 'tuple()' with 0 positional arguments and keyword arguments is not supported by NatPy


def range_1_2_3_4() -> None:
    y = range(1, 2, 3, 4)  # ERR too many positional arguments to 'range': expected at most 3, got 4


def len_1_a_1() -> None:
    y = len(1, **{"a": 1})  # ERR 'len()' with 1 positional argument and keyword arguments is not supported by NatPy


def bool_1_a_1() -> None:
    y = bool(1, **{"a": 1})  # ERR 'bool()' with 1 positional argument and keyword arguments is not supported by NatPy


def ord_1_a_1() -> None:
    y = ord(1, **{"a": 1})  # ERR 'ord()' with 1 positional argument and keyword arguments is not supported by NatPy


def zip_set_1_y_set_zip_1() -> None:
    zip = 1
    y = zip(1)  # ERR 'int' object is not callable


def int_1_sep_set_end_set() -> None:
    y = int(1, sep="", end="")  # ERR 'int()' with 1 positional argument and keyword arguments is not supported by NatPy


def pow_at_1_at_2_key_set() -> None:
    y = pow([1], [2], key=lambda q: q)  # ERR 'pow()' with 2 positional arguments and keyword arguments is not supported by NatPy


def int_at_1_at_2_key_set() -> None:
    y = int([1], [2], key=lambda q: q)  # ERR 'int()' with 2 positional arguments and keyword arguments is not supported by NatPy


def divmod_at_1_at_2_key_set() -> None:
    y = divmod([1], [2], key=lambda q: q)  # ERR 'divmod()' with 2 positional arguments and keyword arguments is not supported by NatPy


def __main__() -> int:
    return 0
