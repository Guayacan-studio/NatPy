# Container displays, comprehensions, unpacking and `for`, on operands of every kind: each line's exact diagnostics (testing.md §4).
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


def math_items_set_at() -> None:
    math.items = []  # ERR cannot assign 'math.items' from another module: only module 'math' itself can rebind its variables


def n1_a_at_int_1() -> None:
    y = (1, "a")[int](1)  # ERR tuple indices must be integers, not 'type'  # ERR cannot call a value of no known type: annotate the variable or the display it comes from


def pop_0() -> None:
    y = ().pop(0)  # ERR 'tuple' has no method 'pop'


def add_at_color() -> None:
    y = [[]] + [Color]  # ERR incompatible type: 'list' is not assignable to 'type[Color]'  # ERR incompatible type: 'type[Color]' is not assignable to 'list'


def x_2_set_at_x_2_append() -> None:
    x2 = []  # ERR cannot infer element type of empty list literal '[]'
    x2.append(none_fn(1))


def mul_list_1() -> None:
    y = (*list, 1)  # ERR cannot unpack a value of type '<unknown>' with '*' in a display: it has no known element type


def as_t_set_1_a[T]() -> None:
    y: T = (1, "a")  # ERR incompatible type: 'tuple[int, str]' is not assignable to 'T'


def at_0_1_set_at_1() -> None:
    ()[0:1] = [1]  # ERR 'tuple' object is not subscriptable  # ERR 'tuple' object does not support item assignment


def x_at_0_1_set_at_1_vector_int(x: vector[int]) -> None:
    x[0:1] = [1]  # ERR 'cython.libcpp.vector[int]' is indexed with an integer, not a slice  # ERR incompatible type: 'list[int]' is not assignable to 'int'


def as_tuple_at_float_object_set() -> None:
    y: tuple[float, object] = ()  # ERR incompatible type: 'tuple' is not assignable to 'tuple[float, object]'


def c_at_0_1_set_at_1() -> None:
    C[0:1] = [1]  # ERR 'type[C]' object is not subscriptable


def mul_none_1() -> None:
    y = (*None, 1)  # ERR cannot unpack a possibly-None value of type 'None | None' with '*': narrow it first


def color_items_set_at() -> None:
    Color.items = []  # ERR type object 'Color' has no attribute 'items'


def at_1_2_at_x_float(x: float) -> None:
    y = [1, 2][x]  # ERR subscript key of type 'float' is neither 'int' nor a 'SupportsIndex'/'slice'


def as_type_at_c_set_1_a() -> None:
    y: type[C] = (1, "a")  # ERR incompatible type: 'tuple[int, str]' is not assignable to 'type[C]'


def n1_a_at_x_bool(x: bool) -> None:
    y = (1, "a")[x]


def x_2_set_at_x_2_append_2() -> None:
    x2 = []  # ERR cannot infer element type of empty list literal '[]'
    x2.append(())


def x_2_set_x_2_at_a() -> None:
    x2 = {}  # ERR cannot infer element type of empty dict literal '{}'
    x2["a"] = ...


def at() -> None:
    y = ([],)  # ERR cannot infer element type of empty list literal '[]'


def a_mul_b_set_at() -> None:
    a, *b = []  # ERR cannot unpack a value of type 'list': only a tuple, a list or another sequence can be unpacked


def a_mul_b_set() -> None:
    a, *b = ()  # ERR cannot unpack 0 tuple value(s) into at least 1 target(s)


def a_set_b_set_at() -> None:
    a = b = []  # ERR cannot infer element type of empty list literal '[]'


def at_1() -> None:
    y = {[], 1}


def mul_int_1() -> None:
    y = (*int, 1)  # ERR cannot unpack a value of type 'type' with '*' in a display: it has no known element type


def fn_items_set_at() -> None:
    fn.items = []  # ERR 'function' object has no attribute 'items'


def int_at_0_1_set_at_1() -> None:
    int[0:1] = [1]  # ERR 'type' object is not subscriptable


def as_t_set_at_1_2[T]() -> None:
    y: T = [1, 2]  # ERR incompatible type: 'list[int]' is not assignable to 'T'


def n1_a_at_x_v(x: V) -> None:
    y = (1, "a")[x]  # ERR tuple indices must be integers, not 'V'


def missing_at_0_1_set_at_1() -> None:
    missing()[0:1] = [1]  # ERR name 'missing' is not defined


def at_1_2_at_x_mode(x: Mode) -> None:
    y = [1, 2][x]  # ERR subscript key of type 'Mode' is neither 'int' nor a 'SupportsIndex'/'slice'


def at_1_2_at_x_t[T](x: T) -> None:
    y = [1, 2][x]  # ERR subscript key of type 'T' is neither 'int' nor a 'SupportsIndex'/'slice'


def n1_a_at_x_float(x: float) -> None:
    y = (1, "a")[x]  # ERR tuple indices must be integers, not 'float'


def lambda_a_a_1() -> None:
    y = {(lambda a: a), 1}  # ERR cannot infer the type of a lambda inside a set literal


def n1_a_at_x_mode(x: Mode) -> None:
    y = (1, "a")[x]  # ERR tuple indices must be integers, not 'Mode'


def as_exception_set_1_a() -> None:
    y: Exception = (1, "a")  # ERR incompatible type: 'tuple[int, str]' is not assignable to 'Exception'


def as_t_set_lambda_a_a[T]() -> None:
    y: T = (lambda a: a)


def x_2_set_at_x_2_append_4() -> None:
    x2 = []  # ERR cannot infer element type of empty list literal '[]'
    x2.append([])


def lambda_a_a_at() -> None:
    y = [[(lambda a: a)], []]  # ERR cannot infer the type of a lambda inside a list literal


def as_set_at_object_set_a_1() -> None:
    y: set[object] = {"a": 1}  # ERR incompatible type: 'dict[str, int]' is not assignable to 'set[object]'  # ERR a dict literal cannot fill a 'set' slot


def n1_a_at_x_int_none(x: int | None) -> None:
    y = (1, "a")[x]  # ERR tuple indices must be integers, not 'int'


def at_none_mul_2_add_at_none() -> None:
    y = [None] * 2 + [none_fn(1)]


def add_at_x_frozenset_int(x: frozenset[int]) -> None:
    y = [[]] + [x]  # ERR incompatible type: 'list' is not assignable to 'frozenset[int]'  # ERR incompatible type: 'frozenset[int]' is not assignable to 'list'


def add_at_x_tuple_int(x: tuple[int, ...]) -> None:
    y = [[]] + [x]  # ERR incompatible type: 'list' is not assignable to '_VarTuple[int]'  # ERR incompatible type: '_VarTuple[int]' is not assignable to 'list'


def x_2_set_at_x_2_append_object(x: object) -> None:
    x2 = []  # ERR cannot infer element type of empty list literal '[]'
    x2.append(x)


def n1_a_sort_key_set_lambda_q() -> None:
    y = (1, "a").sort(key=lambda q: q)  # ERR 'tuple' has no method 'sort'


def get_a_missing() -> None:
    y = {}.get("a", missing())  # ERR name 'missing' is not defined


def set_call() -> None:
    () = ()


def n1_a_mul_1_5() -> None:
    y = (1, "a") * 1.5  # ERR no matching operator overload for 'tuple * float': neither operand defines a compatible '__mul__'/'__rmul__'


def get_a() -> None:
    y = {}.get("a", {})


def n1_a_mul_ab() -> None:
    y = (1, "a") * "ab"  # ERR no matching operator overload for 'tuple * str': neither operand defines a compatible '__mul__'/'__rmul__'


def p_set_a_1_array_int(p: array[int]) -> None:
    p = {"a": 1}  # ERR incompatible type: 'dict[str, int]' is not assignable to 'array[int]'  # ERR incompatible type: 'str' is not assignable to 'int'


def n1_a_mul_big() -> None:
    y = (1, "a") * 99999999999999999999  # ERR integer literal 99999999999999999999 does not fit a 64-bit 'int'; only a 'cython.libc.stdint.uint64_t'


def __main__() -> int:
    return 0
