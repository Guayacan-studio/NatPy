# Attributes, calls and their arguments, `del`, `with`, `raise`, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


def shape() -> None:
    y = Shape(...)  # ERR cannot instantiate abstract class 'Shape': it does not implement the abstract method 'area'


def c_x() -> None:
    y = C.x  # ERR 'C.x' is an instance field with no class-body value: read it from an instance, or declare a class variable


def raise_err_from_color() -> None:
    raise Err() from Color  # ERR exception causes must derive from BaseException: 'type[Color]' cannot be raised


def del_int_x() -> None:
    del int.x  # ERR type object 'int' has no attribute 'x' in NatPy  # ERR cannot delete attribute 'x'


def many_mul_x_level(x: Level) -> None:
    y = many(*x)  # ERR 'Level' object is not iterable


def with_x_vector_int(x: vector[int]) -> None:
    with x:  # ERR 'with' statement target of type 'vector' must declare both '__enter__' and '__exit__'
        pass


def raise_err_from_x_t[T](x: T) -> None:
    raise Err() from x


def list_sort_key_set_lambda_q_q() -> None:
    y = list.sort(key=lambda q: q)  # ERR 'list.sort()' is an instance method called through its class: pass the instance as the first argument


def del_int() -> None:
    del int


def x_items_c(x: C) -> None:
    y = x.items()  # ERR 'items' is a field of 'C' of type 'list[int]', not a method: 'list[int]' object is not callable


def cython_address() -> None:
    y = cython.address(...)  # ERR cython.address() takes the address of a variable, a field or an element, not of a temporary value


def many_mul_x_str_none(x: str | None) -> None:
    y = many(*x)  # ERR cannot iterate over a possibly-None value of type 'str | None': narrow it first


def with_x_cython_pointer_cython_int(x: cython.pointer[cython.int]) -> None:
    with x:  # ERR 'with' statement target of type 'pointer' must declare both '__enter__' and '__exit__'
        pass


def del_fn_x() -> None:
    del fn.x  # ERR 'function' object has no attribute 'x'  # ERR cannot delete attribute 'x'


def global_math() -> None:
    global math


def color_fn() -> None:
    y = Color(fn)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name


def table_a_set_1() -> None:
    y = table(a=1)  # ERR 'dict[str, int]' object is not callable


def n1_5_pop_0() -> None:
    y = 1.5.pop(0)  # ERR 'float' object has no attribute 'pop'


def box_ident() -> None:
    y = Box(ident)  # ERR cannot infer the type arguments of 'Box()'


def with_ident() -> None:
    with ident:  # ERR 'ident' is generic, so as a value it needs the signature to use it at: annotate the target, e.g. 'f: Callable[[list[int]], int] = ident', or call it  # ERR 'with' statement target must declare both '__enter__' and '__exit__'
        pass


def a_mul_b_set_x_sequence_int(x: Sequence[int]) -> None:
    a, *b = x


def del_x() -> None:
    del ().x  # ERR cannot delete attribute 'x'


def del_1_5_x() -> None:
    del 1.5.x  # ERR 'float' object has no attribute 'x'  # ERR cannot delete attribute 'x'


def box_a_set_1() -> None:
    y = Box(a=1)  # ERR unknown keyword argument 'a'; '__init__' has no parameter of that name  # ERR cannot infer the type arguments of 'Box()'


def color_c() -> None:
    y = Color(C)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name


def x_x_err(x: Err) -> None:
    y = x.x  # ERR 'Err' object has no attribute 'x'


def a_b_set_fn_fn() -> None:
    a, b = fn, fn


def lambda_fn() -> None:
    y = lambda: fn


def color_a_set_1() -> None:
    y = Color(a=1)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name


def x_x_level(x: Level) -> None:
    y = x.x  # ERR 'Level' object has no attribute 'x'


def x_a_set_1_int(x: int) -> None:
    y = x(a=1)  # ERR 'int' object is not callable


def list_get_1() -> None:
    y = list.get(1)  # ERR type object 'list' has no attribute 'get' in NatPy


def a_mul_b_set_x_t[T](x: T) -> None:
    a, *b = x  # ERR cannot unpack a value of type 'T': only a tuple, a list or another sequence can be unpacked


def color_gen_2() -> None:
    y = Color(gen(2))  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name


def n1_5_format_1() -> None:
    y = 1.5.format(1)  # ERR 'float' object has no attribute 'format'


def many_mul_c_1_m() -> None:
    y = many(*C(1).m)  # ERR 'Callable[[int], int]' object is not iterable


def color_x_color(x: Color) -> None:
    y = Color(x)


def color_x_object(x: object) -> None:
    y = Color(x)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name


def color_x_v_none(x: V | None) -> None:
    y = Color(x)  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name


def cython_sizeof_table() -> None:
    y = cython.sizeof(table)


def raise_err_from_x_type_c(x: type[C]) -> None:
    raise Err() from x  # ERR exception causes must derive from BaseException: 'type[C]' cannot be raised


def limit_sort_key_set_lambda_q_q() -> None:
    y = LIMIT.sort(key=lambda q: q)  # ERR 'int' object has no attribute 'sort'


def p_set_q_b_q_t_none[T, B: C](p: B, q: T | None) -> None:
    p = q


def c_m_q_b[B: C](q: B) -> None:
    y = C.m(q)  # ERR 'C.m(obj, ...)' needs an instance of 'C' as 'obj', not 'B'


def c_m_q_t_none[T](q: T | None) -> None:
    y = C.m(q)  # ERR cannot use a possibly-None value of type 'T | None' where 'C'


def x_getitem_slice_1_mode(x: Mode) -> None:
    y = x.__getitem__(slice(1))


def x_getitem_key_set_len_mode(x: Mode) -> None:
    y = x.__getitem__(key=len)  # ERR no @overload of '__getitem__' accepts argument types


def x_index_a_b_tuple_int_str(x: tuple[int, str]) -> None:
    y = x.index("a", "b")  # ERR 'tuple.index' start/stop must be an 'int', not 'str'


def x_get_x_set_1_dict_str_int(x: dict[str, int]) -> None:
    y = x.get(x=1)  # ERR unknown keyword argument 'x'; 'get' has no parameter of that name


def x_upper_mode(x: Mode) -> None:
    y = x.upper


def x_index_tuple_int_str(x: tuple[int, str]) -> None:
    y = x.index()  # ERR 'tuple.index' takes a value and optional start/stop positions


def x_count_a_2_tuple_int_str(x: tuple[int, str]) -> None:
    y = x.count("a", 2)  # ERR 'tuple.count' takes one positional argument


def bool_x() -> None:
    y = bool.x  # ERR type object 'bool' has no attribute 'x' in NatPy


def float_x() -> None:
    y = float.x  # ERR type object 'float' has no attribute 'x' in NatPy


def slice_call() -> None:
    y = slice()  # ERR missing required argument 'start' of 'slice'


def cython_sizeof() -> None:
    y = cython.sizeof()  # ERR sizeof() takes exactly 1 argument: a type or a value


def cython_likely() -> None:
    y = cython.likely()  # ERR likely() takes exactly 1 argument: a condition


def object_a_b() -> None:
    y = object("a", "b")  # ERR 'object()' with 2 positional arguments is not supported by NatPy


def cython_address_2() -> None:
    y = cython.address()  # ERR address() takes exactly 1 argument: a variable, a field or an element


def x_p_1_type_c(x: type[C]) -> None:
    y = x.p(1)  # ERR 'C.p' is an instance attribute: read it from an instance


def object_a_1() -> None:
    y = object(**{"a": 1})  # ERR 'object()' with 0 positional arguments and keyword arguments is not supported by NatPy


def slice_a_1_2_3() -> None:
    y = slice("a", 1, 2, 3)  # ERR too many positional arguments to 'slice': expected at most 3, got 4


def cython_declare_v_a() -> None:
    y = cython.declare(V, a)  # ERR name 'a' is not defined


def cython_address_v_a() -> None:
    y = cython.address(V, a)  # ERR name 'a' is not defined  # ERR address() takes exactly 1 argument: a variable, a field or an element


def x_union_key_set_len_mode(x: Mode) -> None:
    y = x.union(key=len)  # ERR 'str' object has no attribute 'union'  # ERR 'len' is a compiler builtin with no declaration to take a reference to: it can only be passed where the expected argument type is known


def x_getitem_1_rich(x: Rich) -> None:
    y = x.__getitem__(1)


def x_update_dict_str_int(x: dict[str, int]) -> None:
    y = x.update  # ERR 'update' collects *args or **kwargs, so it has no fixed Callable signature as a value


def x_eq_missing_object(x: object) -> None:
    y = x.__eq__(missing)  # ERR name 'missing' is not defined


def cython_offsetof_cython_int_1() -> None:
    y = cython.offsetof(cython.int, 1)  # ERR offsetof() field name must be a string literal


def cython_offsetof_abc_utf_sub_8() -> None:
    y = cython.offsetof("abc", "utf-8")  # ERR a string cannot be used as a type expression: write 'abc' without the quotes


def x_get_a_1_dict_str_int(x: dict[str, int]) -> None:
    y = x.get(**{"a": 1})  # ERR cannot spread '**' argument into 'get': a call-site '**expr' spread can only be collected into a '**kwargs' parameter


def __main__() -> int:
    return 0
