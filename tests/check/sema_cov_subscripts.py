# Subscripts and slices, read, stored and deleted, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


def x_at_int_1_list_c(x: list[C]) -> None:
    y = x[int](1)  # ERR subscript key of type 'type' is neither 'int' nor a 'SupportsIndex'/'slice'  # ERR 'C' object is not callable


def del_x_at_a_cython_int(x: cython.int) -> None:
    del x["a"]  # ERR 'cython.int' is indexed with an integer, not 'str'  # ERR cannot delete subscript: class 'cython.int' does not define '__delitem__'


def math_at_int_1() -> None:
    y = math[int](1)  # ERR 'math' is a module, which takes no type arguments


def abc_at_x_t[T](x: T) -> None:
    y = "abc"[x:]  # ERR slice bound must be an 'int' or 'int | None' expression, not 'T'


def x_at_int_1_ordereddict_str_int(x: OrderedDict[str, int]) -> None:
    y = x[int](1)  # ERR incompatible type: 'type' is not assignable to 'str'  # ERR subscript key of type 'type' does not match '_OrderedDict's item dunder key parameter of type 'str'


def box_1() -> None:
    y = Box(*[1])  # ERR cannot spread '*' argument into '__init__': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time


def at_a_b_set_gen_2() -> None:
    [a, b] = gen(2)  # ERR cannot unpack a value of type 'Generator[int]': only a tuple, a list or another sequence can be unpacked


def c_1_m_at_int_1() -> None:
    y = C(1).m[int](1)  # ERR 'm' is not generic


def del_of_a_list_of_targets(x: list[int], y: dict[str, int]) -> None:
    del []
    del (x[0], [y["a"]])
    del (x[LIMIT.x],)  # ERR 'int' object has no attribute 'x'


def box_at_0_1() -> None:
    y = Box[0, 1]  # ERR a literal cannot be used as a type expression


def color_at_0_1() -> None:
    y = Color[0, 1]  # ERR incompatible key type: 'tuple[int, int]' is not assignable to 'str'


def del_x_at_a_t[T](x: T) -> None:
    del x["a"]  # ERR '__delitem__' is not available on type parameter 'T'


def x_at_0_1_rich(x: Rich) -> None:
    y = x[0, 1]  # ERR incompatible type: 'tuple[int, int]' is not assignable to 'int'  # ERR subscript key of type 'tuple[int, int]' does not match 'Rich's item dunder key parameter of type 'int'


def box_at_int_get_1() -> None:
    y = Box[int].get(1)  # ERR 'Box[int].get' is an instance method: call it on an instance


def raise_err_from_box_at_int() -> None:
    raise Err() from Box[int]  # ERR exception causes must derive from BaseException: 'type[Box[int]]' cannot be raised


def del_x_at_a_tuple_int_str(x: tuple[int, str]) -> None:
    del x["a"]  # ERR tuple indices must be integers, not 'str'  # ERR cannot delete subscript: class 'tuple[int, str]' does not define '__delitem__'


def ident_1() -> None:
    y = ident(*[1])  # ERR cannot spread '*' argument into 'ident': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time


def del_x_at_a_array_int(x: array[int]) -> None:
    del x["a"]  # ERR incompatible type: 'str' is not assignable to 'int'  # ERR subscript key of type 'str' does not match 'array's item dunder key parameter of type 'int'


def x_at_int_1_list_object(x: list[object]) -> None:
    y = x[int](1)  # ERR subscript key of type 'type' is neither 'int' nor a 'SupportsIndex'/'slice'  # ERR 'object' object is not callable: the static type names no signature to call it with


def del_box_at_a() -> None:
    del Box["a"]  # ERR a string cannot be used as a type expression: write 'a' without the quotes


def at_a_b_set_none() -> None:
    [a, b] = None  # ERR cannot unpack a value that may be None: 'None | None'


def color_1() -> None:
    y = Color(*[1])  # ERR 'Color(...)' takes one 'int', the value of a member; 'Color["NAME"]' finds one by its name


def box_at_1() -> None:
    y = Box[...](1)  # ERR '...' names no parameter types: write them


def box_at_none_1() -> None:
    y = Box[None](1)  # ERR incompatible type: 'int' is not assignable to '_NoneType'


def missing_1() -> None:
    y = missing(*[1])  # ERR cannot spread '*' argument into this call: only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time  # ERR name 'missing' is not defined


def abc_at_x_cython_int(x: cython.int) -> None:
    y = "abc"[x:]


def cython_address_box_at_int() -> None:
    y = cython.address(Box[int])  # ERR cython.address() takes the address of a variable, a field or an element, not of a temporary value


def abc_at_x_cython_ulonglong(x: cython.ulonglong) -> None:
    y = "abc"[x:]  # ERR slice bound must be an 'int' or 'int | None' expression, not 'cython.ulonglong'


def p_at_q_sequence_int_q_cython_int(p: Sequence[int], q: cython.int) -> None:
    y = p[q]


def p_at_q_range_q_bool(p: range, q: bool) -> None:
    y = p[q]


def p_at_1_5_cython_int(p: cython.int) -> None:
    y = p[1.5]  # ERR 'cython.int' is indexed with an integer, not 'float'


def p_at_gen_2_cython_int(p: cython.int) -> None:
    y = p[gen(2)]  # ERR 'cython.int' is indexed with an integer, not 'Generator[int]'


def n1_a_at_0_1_set_q_tuple_int_str(q: tuple[int, str]) -> None:
    (1, "a")[0:1] = q  # ERR incompatible type: 'tuple[int, str]' is not assignable to 'tuple[int]'  # ERR 'tuple' object does not support item assignment


def p_at_q_sequence_int_q_t_none[T](p: Sequence[int], q: T | None) -> None:
    y = p[q]  # ERR incompatible type: 'T' is not assignable to 'int'


def slice_at_1_start_set_1() -> None:
    y = slice([1], start=1)  # ERR duplicate argument for parameter 'start' of 'slice'


def cython_declare_at_int() -> None:
    y = cython.declare[int]()  # ERR unresolved type 'declare' in module 'cython'


def sum_at_int_1() -> None:
    y = sum[int](1)  # ERR incompatible type: 'int' is not assignable to '_Iterable[int]'


def type_at_int_1() -> None:
    y = type[int](1)  # ERR 'type' takes no type arguments


def cython_address_at_int() -> None:
    y = cython.address[int]()  # ERR cython.address cannot be subscripted; write cython.address(x)


def cython_offsetof_at_int() -> None:
    y = cython.offsetof[int]()  # ERR cython.offsetof cannot be subscripted; write cython.offsetof(T, "field")


def x_get_1_dict_str_int(x: dict[str, int]) -> None:
    y = x.get(*[1])  # ERR cannot spread '*' argument into 'get': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time


def __main__() -> int:
    return 0
