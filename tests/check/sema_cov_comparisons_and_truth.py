# Comparisons, `in`, `is`, `and`/`or`, truth tests and conditional expressions, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


def n1_2_or_at() -> None:
    y = {1, 2} or []  # ERR cannot infer element type of empty list literal '[]'


def for_a_b_in_x_cython_pointer_cython_int(x: cython.pointer[cython.int]) -> None:
    for a, b in x:  # ERR 'cython.pointer[cython.int]' object is not iterable  # ERR cannot unpack a value of type 'cython.int': only a tuple, a list or another sequence can be unpacked
        pass


def x_ne_a_callable_int_none(x: Callable[[int], None]) -> None:
    y = x != "a"  # ERR cannot compare incompatible types 'Callable[[int], None]' and 'str' with '!=': neither is a subtype of the other


def lambda_a_a_or_at() -> None:
    y = (lambda a: a) or []  # ERR the value of 'or' needs operands with a type of their own: bind a function to a 'Callable'-annotated variable first, or use the chain only as a


def n1_lt_at_lt_3() -> None:
    y = 1 < [] < 3  # ERR '<' not supported between 'int' and 'list': the comparison dunder does not accept that operand  # ERR '<' not supported between 'list' and 'int': the comparison dunder does not accept that operand


def n1_lt_none_lt_3() -> None:
    y = 1 < None < 3  # ERR '<' not supported between 'int' and 'None'  # ERR '<' not supported between 'None' and 'int'


def n1_lt_gen_2_lt_3() -> None:
    y = 1 < gen(2) < 3  # ERR cannot compare 'int' and 'Generator[int]' with '<'  # ERR cannot compare 'Generator[int]' and 'int' with '<'


def n1_if_limit_gt_2_else_none() -> None:
    y = (1 if LIMIT > 2 else None)(a=1)  # ERR calling a value that may be None: 'int | None'


def color_at_1_if_limit_gt_2() -> None:
    y = Color[(1 if LIMIT > 2 else None)]  # ERR incompatible type: a possibly-None key for a 'dict[str, Color]'


def x_if_limit_gt_1_else_1_range(x: range) -> None:
    y = x if LIMIT > 1 else 1


def none_if_limit_gt_1_else_x_vector_int(x: vector[int]) -> None:
    y = None if LIMIT > 1 else x  # ERR a 'cython.libcpp.vector[int]' value cannot be None: convert it to a Python type first, e.g. with int(...)


def x_or_at_vector_int(x: vector[int]) -> None:
    y = x or []  # ERR 'cython.libcpp.vector[int]' has no truth value: test its 'size()'  # ERR cannot infer element type of empty list literal '[]'


def or_at() -> None:
    y = {} or []


def n1_lt_lt_3() -> None:
    y = 1 < {} < 3  # ERR '<' not supported between 'int' and 'dict'  # ERR '<' not supported between 'dict' and 'int'


def x_is_x_v(x: V) -> None:
    y = x is x  # ERR 'is' compares object identity, which a @value_type does not have


def as_list_at_list_at_int_set() -> None:
    y: list[list[int]] = [q for q in [1, 2]]  # ERR incompatible type: 'int' is not assignable to 'list[int]'


def n1_in_color() -> None:
    y = 1 in Color  # ERR 'in' requires a builtin container or a class defining '__contains__'


def gen_2_or_at() -> None:
    y = gen(2) or []  # ERR a generator is always true: iterate it, or test a list made from it  # ERR cannot infer element type of empty list literal '[]'


def x_ne_a_cython_int(x: cython.int) -> None:
    y = x != "a"  # ERR cannot compare 'cython.int' and 'str' with '!='


def for_a_b_in_fn() -> None:
    for a, b in fn:  # ERR a function is not iterable  # ERR cannot unpack a value whose type is not known
        pass


def for_at_in_at_1_2() -> None:
    for [] in [1, 2]:  # ERR cannot unpack a value of type 'int': only a tuple, a list or another sequence can be unpacked
        pass


def x_is_x_callable_int_int(x: Callable[[int], int]) -> None:
    y = x is x  # ERR 'is' compares object identity, which a function value does not have


def sub_1_or_at() -> None:
    y = -1 or []  # ERR cannot infer element type of empty list literal '[]'


def ident_and_1() -> None:
    y = ident and 1  # ERR the value of 'and' needs operands with a type of their own: bind a function to a 'Callable'-annotated variable first, or use the chain only as a


def n0_or_x_cython_int(x: cython.int) -> None:
    y = 0 or x


def x_is_x_vector_int(x: vector[int]) -> None:
    y = x is x  # ERR 'is' compares object identity, which a flat numeric value does not have


def for_a_b_in_at() -> None:
    for a, b in []:  # ERR cannot unpack a value whose type is not known
        pass


def n1_lt_big_lt_3() -> None:
    y = 1 < 99999999999999999999 < 3  # ERR integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t'


def for_x_in_at_1_2_object(x: object) -> None:
    for x in [1, 2]:  # ERR the loop stores 'int' into 'x', which already holds 'object'
        pass


def x_2_set_at_x_2_append_3() -> None:
    x2 = []  # ERR cannot infer element type of empty list literal '[]'
    x2.append((q for q in [1, 2]))


def lambda_a_a_if_lambda_a_a() -> None:
    y = (lambda a: a) if (lambda a: a) else (lambda a: a)  # ERR a lambda is always true: call it, or drop the test  # ERR cannot infer the type of a lambda that is a branch next to another one: annotate the target, e.g. 'f: Callable[[int], int]'


def at_or_at() -> None:
    y = [] or []  # ERR cannot infer element type of empty list literal '[]'


def none_or_at() -> None:
    y = None or []


def n1_in_x_int(x: int) -> None:
    y = 1 in x  # ERR 'in' requires a builtin container or a class defining '__contains__'


def x_or_at_v(x: V) -> None:
    y = x or []  # ERR cannot infer element type of empty list literal '[]'


def n1_lt_ab_lt_3() -> None:
    y = 1 < "ab" < 3  # ERR '<' not supported between 'int' and 'str'  # ERR '<' not supported between 'str' and 'int'


def x_is_x_float(x: float) -> None:
    y = x is x  # ERR 'is' compares object identity, which a flat numeric value does not have


def x_ne_a_int(x: int) -> None:
    y = x != "a"  # ERR cannot compare incompatible types 'int' and 'str' with '!=': neither is a subtype of the other


def none_eq_gen_2() -> None:
    y = None == gen(2)  # ERR cannot compare 'None' and 'Generator[int]' with '=='


def x_or_at_t[T](x: T) -> None:
    y = x or []  # ERR cannot infer element type of empty list literal '[]'


def sub_1_if_sub_1_else_sub() -> None:
    y = -1 if -1 else -1


def at_if_at_else_at() -> None:
    y = [] if [] else []  # ERR cannot infer element type of empty list literal '[]'


def q_1_for_q_in_x() -> None:
    y = {q: 1 for q in {x}}  # ERR name 'x' is not defined


def fn_if_limit_gt_1_else_1() -> None:
    y = fn if LIMIT > 1 else 1  # ERR the branches are callables of different signatures


def for_a_b_in_c() -> None:
    for a, b in C:  # ERR 'type[C]' object is not iterable  # ERR cannot unpack a value of type 'C': only a tuple, a list or another sequence can be unpacked
        pass


def none_if_limit_gt_1_else_fn() -> None:
    y = None if LIMIT > 1 else fn  # ERR the branches are callables of different signatures


def x_and_1_tuple_int_str(x: tuple[int, str]) -> None:
    y = x and 1


def for_a_b_in_x_err(x: Err) -> None:
    for a, b in x:  # ERR 'Err' object is not iterable  # ERR cannot unpack a value whose type is not known
        pass


def as_exception_set_q_for_q_in() -> None:
    y: Exception = (q for q in [1, 2])  # ERR incompatible type: 'list[int]' is not assignable to 'Exception'


def add_at_1_if_limit_gt_2() -> None:
    y = [[]] + [(1 if LIMIT > 2 else None)]  # ERR incompatible type: 'list' is not assignable to 'int'  # ERR incompatible type: 'int' is not assignable to 'list'


def x_if_limit_gt_1_else_1_callable_int_none(x: Callable[[int], None]) -> None:
    y = x if LIMIT > 1 else 1


def as_tuple_at_float_object_set_1() -> None:
    y: tuple[float, object] = (1 if LIMIT > 2 else None)  # ERR value may be None: 'int | None' assigned to a non-nullable target of type 'tuple[float, object]'  # ERR incompatible type: 'int' is not assignable to 'tuple[float, object]'


def at_x_z_w_set_x_if_tuple_float_object_z_tuple_tuple_int_int_str(x: tuple[float, object], z: tuple[tuple[int, int], str]) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_tuple_float_object_z_tuple_c(x: tuple[float, object], z: tuple[C, ...]) -> None:
    y = [x, z]  # ERR cannot convert '_VarTuple[C]' to '_VarTuple[object]': '_VarTuple' is @final, so no view subclass can be synthesized for it
    w = x if LIMIT > 2 else z
    v = x or z


def p_eq_int_type_c(p: type[C]) -> None:
    y = p == int


def p_eq_c_iterable_int(p: Iterable[int]) -> None:
    y = p == C


def ident_at_math_1_if_limit_gt() -> None:
    y = ident[math]((1 if LIMIT > 2 else None))  # ERR unresolved type name 'math'


def at_x_z_w_set_x_if_tuple_int_z_tuple_float_object(x: tuple[int, ...], z: tuple[float, object]) -> None:
    y = [x, z]  # ERR cannot convert '_VarTuple[int]' to '_VarTuple[object]': '_VarTuple' is @final, so no view subclass can be synthesized for it
    w = x if LIMIT > 2 else z
    v = x or z


def or_a_1() -> None:
    y = () or {"a": 1}


def fn_or_q_callable_int_int_none(q: Callable[[int], int] | None) -> None:
    y = fn or q  # ERR cannot convert 'Callable[[int], int] | None' to 'Callable[[int, str], int] | None': it takes 1 parameter, the slot passes 2


def at_x_z_w_set_x_if_cython_bint_z_bool(x: cython.bint, z: bool) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def p_if_limit_gt_1_else_q_callable_int_none_q_callable_int_int_none(p: Callable[[int], None], q: Callable[[int], int] | None) -> None:
    y = p if LIMIT > 1 else q


def at_x_z_w_set_x_if_cython_float_z_cython_double(x: cython.float, z: cython.double) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def or_q_c(q: C) -> None:
    y = () or q


def p_lt_int_str_none(p: str | None) -> None:
    y = p < int  # ERR cannot order a possibly-None value of type 'str | None': narrow it first  # ERR '<' not supported between 'str' and 'type'


def fn_if_limit_gt_1_else_missing() -> None:
    y = fn if LIMIT > 1 else missing()  # ERR name 'missing' is not defined


def n1_if_limit_gt_2_else_none_v(q: V) -> None:
    y = (1 if LIMIT > 2 else None) % q  # ERR cannot apply operator '%' to a possibly-None value of type 'int | None': narrow it first  # ERR no matching operator overload for 'int % V': neither operand defines a compatible '__mod__'/'__rmod__'


def at_q_for_q_in_at_1_array_int(q: array[int]) -> None:
    y = [(q for q in [1, 2]), q]


def fn_if_limit_gt_1_else_q() -> None:
    y = fn if LIMIT > 1 else (q for q in [1, 2])  # ERR the branches are callables of different signatures


def fn_if_limit_gt_1_else_1_2() -> None:
    y = fn if LIMIT > 1 else (1 if LIMIT > 2 else None)  # ERR the branches are callables of different signatures


def at_x_z_w_set_x_if_uint8_t_z_cython_longlong(x: uint8_t, z: cython.longlong) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_tuple_int_z_list_int_none(x: tuple[int, ...], z: list[int | None]) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_tuple_int_str_none_z_tuple_int(x: tuple[int, str] | None, z: tuple[int, ...]) -> None:
    y = [x, z]  # ERR cannot convert '_VarTuple[int]' to '_VarTuple[object] | None': '_VarTuple' is @final, so no view subclass can be synthesized for it
    w = x if LIMIT > 2 else z
    v = x or z


def box_in_c() -> None:
    y = Box in C  # ERR 'in' requires a builtin container or a class defining '__contains__'


def int_or_c() -> None:
    y = int or C


def p_in_c_c(p: C) -> None:
    y = p in C  # ERR 'in' requires a builtin container or a class defining '__contains__'


def p_in_ab_c(p: C) -> None:
    y = p in "ab"  # ERR 'in <string>' requires string as left operand, not 'C'


def a_1_in_at() -> None:
    y = {"a": 1} in []


def fn_or_q_mode(q: Mode) -> None:
    y = fn or q


def int_eq_q_t[T](q: T) -> None:
    y = int == q


def box_in_q_rich(q: Rich) -> None:
    y = Box in q  # ERR incompatible type: 'type[Box]' is not assignable to 'int'


def p_in_ab_t[T](p: T) -> None:
    y = p in "ab"


def or_q_str_none(q: str | None) -> None:
    y = () or q


def p_in_ab_str_none(p: str | None) -> None:
    y = p in "ab"  # ERR 'in <string>' requires string as left operand, not 'str'


def p_lt_at_tuple_int_str(p: tuple[int, str]) -> None:
    y = p < []  # ERR '<' not supported between 'tuple[int, str]' and 'list': the comparison dunder does not accept that operand


def p_in_color_str_none(p: str | None) -> None:
    y = p in Color  # ERR 'in' requires a builtin container or a class defining '__contains__'


def int_eq_q_iterable_int(q: Iterable[int]) -> None:
    y = int == q


def p_lt_q_list_int_q_err(p: list[int], q: Err) -> None:
    y = p < q  # ERR cannot compare incompatible types 'list[int]' and 'Err' with '<': neither is a subtype of the other  # ERR '<' not supported between 'list[int]' and 'Err': the comparison dunder does not accept that operand


def p_in_q_mode_q_str_none(p: Mode, q: str | None) -> None:
    y = p in q  # ERR cannot test membership in a possibly-None value of type 'str | None': narrow it first


def q_for_q_in_at_1_2_bool(q: bool) -> None:
    y = (q for q in [1, 2]) * q


def at_eq_1_if_limit_gt_2() -> None:
    y = [] == (1 if LIMIT > 2 else None)  # ERR cannot compare incompatible types 'list' and 'int' with '==': neither is a subtype of the other


def p_lt_q_list_int_q_list_object(p: list[int], q: list[object]) -> None:
    y = p < q  # ERR '<' not supported between 'list[int]' and 'list[object]'


def q_for_q_in_at_1_2_object(q: object) -> None:
    y = (q for q in [1, 2]) or q


def p_lt_q_cython_ulonglong_q_level(p: cython.ulonglong, q: Level) -> None:
    y = p < q


def gen_2_or_1_if_limit_gt() -> None:
    y = gen(2) or (1 if LIMIT > 2 else None)  # ERR a generator is always true: iterate it, or test a list made from it


def p_lt_q_list_int_q_tuple_int(p: list[int], q: tuple[int, ...]) -> None:
    y = p < q


def at_q_for_q_in_at_1_cython_int(q: cython.int) -> None:
    y = [(q for q in [1, 2]), q]


def n1_a_mul_1_if_limit_gt() -> None:
    y = (1, "a") * (1 if LIMIT > 2 else None)  # ERR cannot apply operator '*' to a possibly-None value of type 'int | None': narrow it first  # ERR no matching operator overload for 'tuple * int': neither operand defines a compatible '__mul__'/'__rmul__'


def p_at_1_if_limit_gt_2_cython_int(p: cython.int) -> None:
    y = p[(1 if LIMIT > 2 else None)]  # ERR 'cython.int' is indexed with an integer, not 'int'


def p_lt_q_list_int_q_cython_pointer_cython_int(p: list[int], q: cython.pointer[cython.int]) -> None:
    y = p < q  # ERR cannot compare incompatible types 'list[int]' and 'cython.pointer[cython.int]' with '<': their elements hold no value in common  # ERR '<' not supported between 'list[int]' and 'cython.pointer[cython.int]': the comparison dunder does not accept that operand


def at_x_z_w_set_x_if_cython_bint_z_str(x: cython.bint, z: str) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_array_float_z_rich(x: array[float], z: Rich) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def p_if_limit_gt_1_else_q_callable_int_int_none_q_callable_int_none(p: Callable[[int], int] | None, q: Callable[[int], None]) -> None:
    y = p if LIMIT > 1 else q


def at_x_z_w_set_x_if_uint8_t_z_cython_ulong(x: uint8_t, z: cython.ulong) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_cython_longlong_z_uint8_t(x: cython.longlong, z: uint8_t) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_cython_double_z_cython_float(x: cython.double, z: cython.float) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_list_int_none_z_sequence_int(x: list[int | None], z: Sequence[int]) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_tuple_int_z_tuple_int_str_none(x: tuple[int, ...], z: tuple[int, str] | None) -> None:
    y = [x, z]  # ERR cannot convert '_VarTuple[int]' to '_VarTuple[object] | None': '_VarTuple' is @final, so no view subclass can be synthesized for it
    w = x if LIMIT > 2 else z
    v = x or z


def at_x_z_w_set_x_if_callable_int_object_z_callable_int(x: Callable[[int], object], z: Callable[[], int]) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z  # ERR the branches are callables of different signatures
    v = x or z  # ERR cannot convert 'Callable[[], int]' to 'Callable[[int], object]': it takes 0 parameters, the slot passes 1


def at_x_z_w_set_x_if_callable_int_object_z_callable_object_int(x: Callable[[int], object], z: Callable[[object], int]) -> None:
    y = [x, z]
    w = x if LIMIT > 2 else z  # ERR the branches are callables of different signatures
    v = x or z  # ERR the operands of 'or' are callables of different signatures


def __main__() -> int:
    return 0
