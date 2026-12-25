# `isinstance`, `issubclass`, `callable`, `type`, `cast` and `except`, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


def callable_x_object(x: object) -> None:
    y = callable(x)  # ERR callable() argument's static type must be concrete enough to decide


def cython_cast_cython_double_c() -> None:
    y = cython.cast(cython.double, C)  # ERR cython.cast to 'cython.double' needs a number, not 'type[C]'


def cast_c() -> None:
    y = cast(C, ())  # ERR cast from 'tuple' to 'C': unrelated types


def isinstance_1_table() -> None:
    y = isinstance(1, table)  # ERR isinstance()'s second argument must be a class name or a 'type'-typed value


def cast_gen_2_1() -> None:
    y = cast(gen(2), 1)  # ERR unsupported type expression of kind 'Call'


def if_isinstance_x_list_print_x_callable_int_int_none(x: Callable[[int], int] | None) -> None:
    if isinstance(x, list):
        print(x)


def callable_x_int_none(x: int | None) -> None:
    y = callable(x)


def cast_list_at_int_x_mode(x: Mode) -> None:
    y = cast(list[int], x)  # ERR cast from 'Mode' to 'list[int]': unrelated types


def if_isinstance_x_list_print_x_cython_int(x: cython.int) -> None:
    if isinstance(x, list):  # ERR isinstance() against bare 'list' needs an operand typed as that container: the element type cannot be recovered from 'cython.int'
        print(x)


def if_isinstance_lambda_a_a_list_print() -> None:
    if isinstance((lambda a: a), list):
        print((lambda a: a))  # ERR a function or lambda has no type of its own to be an 'object': give it to a 'Callable'-annotated variable first


def cast_c_c_1_m() -> None:
    y = cast(C, C(1).m)  # ERR cast from 'Callable[[int], int]' to 'C': unrelated types


def cast_c_q_for_q_in_at() -> None:
    y = cast(C, (q for q in [1, 2]))  # ERR cast from 'list[int]' to 'C': unrelated types


def cython_cast_cython_double_fn() -> None:
    y = cython.cast(cython.double, fn)  # ERR cython.cast to 'cython.double' needs a number, not 'a function'


def missing_name() -> None:
    y = missing().__name__  # ERR name 'missing' is not defined


def x_class_mode(x: Mode) -> None:
    y = x.__class__  # ERR '.__class__' is not available on 'Mode': an IntEnum/StrEnum erases to 'str' and carries no runtime type of its own


def issubclass_missing_c() -> None:
    y = issubclass(missing, C)  # ERR name 'missing' is not defined  # ERR issubclass()'s first argument must be a class or a 'type'-typed value


def if_isinstance_int_list_print_int() -> None:
    if isinstance(int, list):  # ERR isinstance() against bare 'list' needs an operand typed as that container: the element type cannot be recovered from 'type'
        print(int)


def try_except_box_at_int() -> None:
    try:
        pass
    except Box[int]:  # ERR an 'except' clause may only name an exception class
        pass


def cython_cast_cython_double_x_cython_pointer_cython_int(x: cython.pointer[cython.int]) -> None:
    y = cython.cast(cython.double, x)  # ERR cython.cast converts a pointer only to or from an integer or another pointer, not 'cython.double'


def cast_c_at() -> None:
    y = cast(C, [])  # ERR cast from 'list' to 'C': unrelated types


def none_name() -> None:
    y = None.__name__  # ERR '__name__' is not supported on this expression


def callable_box() -> None:
    y = callable(Box)  # ERR callable() argument's static type must be concrete enough to decide


def cast_c_1_a() -> None:
    y = cast(C, (1, "a"))  # ERR cast from 'tuple[int, str]' to 'C': unrelated types


def isinstance_1_fn() -> None:
    y = isinstance(1, fn)  # ERR isinstance()'s second argument must be a class name or a 'type'-typed value


def isinstance_1_x_err(x: Err) -> None:
    y = isinstance(1, x)  # ERR isinstance()'s second argument must be a class name or a 'type'-typed value


def isinstance_1_missing() -> None:
    y = isinstance(1, missing())  # ERR name 'missing' is not defined  # ERR isinstance()'s second argument must be a class name or a 'type'-typed value


def cast_list_at_int_x_list_str(x: list[str]) -> None:
    y = cast(list[int], x)  # ERR cast from 'list[str]' to 'list[int]': unrelated types


def cython_cast_cython_double_gen_2() -> None:
    y = cython.cast(cython.double, gen(2))  # ERR cython.cast to 'cython.double' needs a number, not 'Generator[int]'


def cast_c_1_if_limit_gt_2() -> None:
    y = cast(C, (1 if LIMIT > 2 else None))


def cython_cast_cython_double_x_mode(x: Mode) -> None:
    y = cython.cast(cython.double, x)  # ERR cython.cast to 'cython.double' needs a number, not 'Mode'


def cython_cast_cython_double_x_t[T](x: T) -> None:
    y = cython.cast(cython.double, x)


def cython_cast_cython_double_x_v_none(x: V | None) -> None:
    y = cython.cast(cython.double, x)  # ERR cython.cast to 'cython.double' needs a number, not 'V'


def if_isinstance_none_list_print_none() -> None:
    if isinstance(None, list):
        print(None)


def if_isinstance_x_list_print_x_t[T](x: T) -> None:
    if isinstance(x, list):
        print(x)


def if_isinstance_x_hasm_print_x_mode(x: Mode) -> None:
    if isinstance(x, HasM):  # ERR isinstance() against the Protocol 'HasM' needs '@runtime_checkable' on it
        print(x)


def try_except_color() -> None:
    try:
        pass
    except Color:  # ERR an 'except' clause may only name an exception class
        pass


def if_isinstance_x_list_print_x_iterator_int(x: Iterator[int]) -> None:
    if isinstance(x, list):  # ERR isinstance() against bare 'list' needs an operand typed as that container: the element type cannot be recovered from '_Iterator[int]'
        print(x)


def if_isinstance_w_set_at_1_list() -> None:
    if isinstance((w := [1]), list):
        print((w := [1]))


def if_isinstance_x_hasm_print_x_tuple_int_str(x: tuple[int, str]) -> None:
    if isinstance(x, HasM):  # ERR isinstance() against the Protocol 'HasM' needs '@runtime_checkable' on it
        print(x)


def if_isinstance_x_vector_at_cython_int_int(x: int) -> None:
    if isinstance(x, vector[cython.int]):  # ERR isinstance() against 'cython.libcpp.vector[cython.int]' is not available: no value carries that type at run time
        print(x)
    else:
        print(x)


def if_isinstance_x_t_or_none_print_int[T](x: int) -> None:
    if isinstance(x, T | None):  # ERR isinstance()'s second argument must be a class name or a 'type'-typed value
        print(x)
    else:
        print(x)


def if_isinstance_x_iterable_at_d_print_iterable_c(x: Iterable[C]) -> None:
    if isinstance(x, Iterable[D]):
        print(x)
    else:
        print(x)


def cast_callable_int_object_x_z_set_callable_int_int(x: Callable[[int], int]) -> None:
    y = cast(Callable[[int], object], x)
    z = cast(list[Callable[[int], object]], [x])


def if_isinstance_x_iterable_at_float_print_iterable_c(x: Iterable[C]) -> None:
    if isinstance(x, Iterable[float]):
        print(x)
    else:
        print(x)


def cast_c_or_none_x_z_set_tuple_int_str_none(x: tuple[int, str] | None) -> None:
    y = cast(C | None, x)  # ERR cast from 'tuple[int, str]' to 'C': unrelated types
    z = cast(list[C | None], [x])  # ERR incompatible type: 'tuple[int, str]' is not assignable to 'C'  # ERR cast from 'list[tuple[int, str] | None]' to 'list[C | None]': unrelated types


def cast_none_p_set_int(p: set[int]) -> None:
    y = cast(None, p)  # ERR cast from 'set[int]' to 'None': unrelated types


def cast_cython_int_x_z_set_cast_level(x: Level) -> None:
    y = cast(cython.int, x)
    z = cast(list[cython.int], [x])


def if_isinstance_x_bool_print_x_else_int(x: int) -> None:
    if isinstance(x, bool):
        print(x)
    else:
        print(x)


def if_isinstance_x_bool_print_x_else_level(x: Level) -> None:
    if isinstance(x, bool):
        print(x)
    else:
        print(x)


def cast_object_or_none_x_z_set_tuple_int_str_none(x: tuple[int, str] | None) -> None:
    y = cast(object | None, x)
    z = cast(list[object | None], [x])


def cast_tuple_at_float_object_x_z_tuple_int_str(x: tuple[int, str]) -> None:
    y = cast(tuple[float, object], x)
    z = cast(list[tuple[float, object]], [x])


def cast_none_p_str_none(p: str | None) -> None:
    y = cast(None, p)


def if_type_math_is_print_math() -> None:
    if type(math) is ():  # ERR 'is' compares object identity, which a fixed tuple does not have
        print(math)


def if_type_math_is_limit_print_math() -> None:
    if type(math) is LIMIT:  # ERR 'is' compares object identity, which a native or numeric value does not have
        print(math)


def if_type_math_is_c_1_m() -> None:
    if type(math) is C(1).m:  # ERR 'is' compares object identity, which a function next to another value does not have
        print(math)


def if_type_p_is_int_print_p_box_int(p: Box[int]) -> None:
    if type(p) is int:
        print(p)


def if_type_math_is_q_print_math_range(q: range) -> None:
    if type(math) is q:  # ERR 'is' compares object identity, which a @value_type does not have
        print(math)


def if_type_lambda_a_a_is_fn() -> None:
    if type((lambda a: a)) is fn:
        print((lambda a: a))  # ERR a function or lambda has no type of its own to be an 'object': give it to a 'Callable'-annotated variable first


def cast_object_x_z_set_cast_list_err(x: Err) -> None:
    y = cast(object, x)
    z = cast(list[object], [x])


def cast_int_x_z_set_cast_list_cython_ulong(x: cython.ulong) -> None:
    y = cast(int, x)
    z = cast(list[int], [x])  # ERR a 'cython.ulong' value may not fit 'int'; convert it with int(...), which raises OverflowError past 2**63 - 1


def cast_type_at_c_x_z_set_type_d(x: type[D]) -> None:
    y = cast(type[C], x)  # ERR cast from 'type[D]' to 'type[C]': unrelated types
    z = cast(list[type[C]], [x])


def cast_iterable_at_c_x_z_set_mode(x: Mode) -> None:
    y = cast(Iterable[C], x)  # ERR cast from 'Mode' to '_Iterable[C]': unrelated types
    z = cast(list[Iterable[C]], [x])


def if_type_lambda_a_a_is_q_vector_int(q: vector[int]) -> None:
    if type((lambda a: a)) is q:  # ERR 'is' compares object identity, which a native or numeric value does not have
        print((lambda a: a))  # ERR a function or lambda has no type of its own to be an 'object': give it to a 'Callable'-annotated variable first


def cast_object_or_none_x_z_set_err(x: Err) -> None:
    y = cast(object | None, x)
    z = cast(list[object | None], [x])


def if_isinstance_x_object_print_x_else_int(x: int) -> None:
    if isinstance(x, object):
        print(x)
    else:
        print(x)


def if_isinstance_x_bool_print_x_else_float(x: float) -> None:
    if isinstance(x, bool):
        print(x)
    else:
        print(x)


def if_isinstance_x_uint_8_t_print_int(x: int) -> None:
    if isinstance(x, uint8_t):
        print(x)
    else:
        print(x)


def cast_cython_float_x_z_set_cast_cython_float(x: cython.float) -> None:
    y = cast(cython.float, x)
    z = cast(list[cython.float], [x])


def if_isinstance_x_cython_char_print_x_int(x: int) -> None:
    if isinstance(x, cython.char):
        print(x)
    else:
        print(x)


def if_isinstance_x_callable_int_print_x_iterable_c(x: Iterable[C]) -> None:
    if isinstance(x, Callable[[], int]):  # ERR isinstance() against 'Callable[[], int]' is not available: no value carries that type at run time
        print(x)
    else:
        print(x)


def cast_tuple_at_int_x_z_set_tuple_int_str_none(x: tuple[int, str] | None) -> None:
    y = cast(tuple[int, ...], x)  # ERR cast from 'tuple[int, str]' to '_VarTuple[int]': unrelated types
    z = cast(list[tuple[int, ...]], [x])  # ERR incompatible type: a possibly-None element in a 'list[_VarTuple[int]]' whose element type is not nullable  # ERR cast from 'list[tuple[int, str] | None]' to 'list[_VarTuple[int]]': unrelated types


def cast_tuple_at_float_object_x_z_callable_int_int(x: Callable[[int], int]) -> None:
    y = cast(tuple[float, object], x)  # ERR cast from 'Callable[[int], int]' to 'tuple[float, object]': unrelated types
    z = cast(list[tuple[float, object]], [x])  # ERR incompatible type: 'Callable[[int], int]' is not assignable to 'tuple[float, object]'  # ERR cast from 'list[Callable[[int], int]]' to 'list[tuple[float, object]]': unrelated types


def cython_cast() -> None:
    y = cython.cast()  # ERR cast() takes exactly 2 arguments: a type and a value


def isinstance_1() -> None:
    y = isinstance(*[1])  # ERR isinstance() cannot take a '*' spread


def cast_call() -> None:
    y = cast()  # ERR missing required argument 'typ' of 'cast'


def isinstance_x_set_1() -> None:
    y = isinstance(x=1)  # ERR 'isinstance()' with 0 positional arguments and keyword arguments is not supported by NatPy


def issubclass_x_set_1() -> None:
    y = issubclass(x=1)  # ERR 'issubclass()' with 0 positional arguments and keyword arguments is not supported by NatPy


def issubclass_1() -> None:
    y = issubclass(*[1])  # ERR issubclass() cannot take a '*' spread


def cython_cast_1_2() -> None:
    y = cython.cast(1, 2)  # ERR a literal cannot be used as a type expression


def callable_a_b() -> None:
    y = callable("a", "b")  # ERR 'callable()' with 2 positional arguments is not supported by NatPy


def type_d_c_int() -> None:
    y = type(D, (C, int))  # ERR 'type()' with 2 positional arguments is not supported by NatPy


def callable_1_a_1() -> None:
    y = callable(1, **{"a": 1})  # ERR 'callable()' with 1 positional argument and keyword arguments is not supported by NatPy


def isinstance_at_1_at_2_key_set() -> None:
    y = isinstance([1], [2], key=lambda q: q)  # ERR 'isinstance()' with 2 positional arguments and keyword arguments is not supported by NatPy


def issubclass_at_1_at_2_key_set() -> None:
    y = issubclass([1], [2], key=lambda q: q)  # ERR 'issubclass()' with 2 positional arguments and keyword arguments is not supported by NatPy


class HasCall:
    def __call__(self) -> int:
        return 1


def given_function() -> Callable[[], int]:
    return lambda: 1


def functions_without_a_class(f: Callable[[], int] | None, h: HasCall | None, o: object) -> None:
    isinstance(given_function(), int)  # ERR isinstance() cannot tell whether a 'Callable[[], int]' is a function: bind it to a name first
    isinstance(f, Callable)  # ERR isinstance() cannot tell whether a 'Callable[[], int]' is a function: test it with 'is not None'
    isinstance(f, int)
    isinstance(HasCall(), Callable)  # ERR isinstance() cannot tell whether a 'HasCall' is a function: bind it to a name first
    isinstance(h, Callable)  # ERR isinstance() cannot tell whether a 'HasCall' is a function: test it with 'is not None'
    isinstance(o, Callable)  # ERR isinstance() cannot tell whether a 'object' is a function: no value carries that type at run time
    isinstance(o, given_function)  # ERR isinstance()'s second argument must be a class name or a 'type'-typed value


def __main__() -> int:
    return 0
