# Sort keys, exception classes, isinstance targets, union members and native containers of a value type: each line's exact diagnostics (testing.md §4)
from __future__ import annotations

import builtins
import math
import cython
from abc import ABC, abstractmethod
from array import array
from collections import OrderedDict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, is_dataclass
from cython.libc.stdint import uint8_t
from cython.libcpp import vector
from enum import Enum, IntEnum, StrEnum
from typing import Callable, ClassVar, Final, Protocol, cast

from natpy import value_type
from natpy import __emit_cpp__
import copy
import typing
import functools
from functools import partial, wraps, lru_cache
from typing import final, Any, Generic, NoReturn, overload, runtime_checkable
from cython.libcpp import unordered_map, unordered_set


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


@value_type
@dataclass
class K0:
    a: int


class K1E(Err):
    pass


class ExG[T](Err):
    v: T


class ExI[T](ExG[int]):
    pass


class ExM[T](Exception, HasM):
    def m(self, a: int = 1) -> int:
        return 1


class SetSub(Iterable[int]):
    def __iter__(self) -> Iterator[int]:
        return iter([1])


class OrderedSub:
    pass


@final
class FinalK:
    pass


@runtime_checkable
class RtP(Protocol):
    def m(self, a: int = 1) -> int: ...


def b3(p: str | C, k: int = 1) -> int:
    if isinstance(p, str):
        x = p
        p = C(1)
        p = C(2)
        for p in [C(1)]:
            pass
        p.x = 1
        p.x += 1
        a, b = p, 1
        a = p = C(3)
        for i in range(3):
            p = C(i)


class NV:
    items: vector[cython.int]
    m: unordered_map[cython.int, cython.int]
    s: unordered_set[cython.int]

    def __init__(self, v: vector[cython.int]) -> None:
        self.items.push_back(1)


@value_type
@dataclass
class NW:
    items: vector[cython.int]
    m: unordered_map[cython.int, cython.int]
    s: unordered_set[cython.int]

    def f(self) -> None:
        y = cython.address(self)  # ERR a @value_type method cannot use 'self' through 'cython.address', which changes or exposes it: 'NW' is a value, and its methods run on it read-only; copy it into a local first ('v = self') or return a new value instead


def isinstance_bd_hasm_rtp_isinstance_os_frozenset_isinstanc[B: C](bd: B, os: OrderedSub) -> None:
    isinstance(bd, (HasM, RtP))  # ERR isinstance() against the Protocol 'HasM' needs '@runtime_checkable' on it
    isinstance(os, frozenset)
    isinstance(C(1), frozenset)  # ERR isinstance() against bare 'frozenset' needs an operand typed as that container: the element type cannot be recovered from 'C' -- name it, e.g. 'frozenset[T]'
    isinstance(gen(1), set)  # ERR isinstance() against bare 'set' needs an operand typed as that container: the element type cannot be recovered from 'Generator[int]' -- name it, e.g. 'set[T]'
    isinstance(math, (HasM, RtP))  # ERR isinstance() against the Protocol 'HasM' needs '@runtime_checkable' on it


def try_pass_except_exi_as_e4() -> None:
    try:
        pass
    except ExI as e4:
        print(e4)
    try:
        pass
    except (list, Color) as e7:  # ERR an 'except' tuple may only name exception classes (exceptions.md §2)  # ERR an 'except' tuple may only name exception classes (exceptions.md §2)
        print(e7)
    try:
        pass
    except ExM as e10:
        print(e10)


def if_e_raise_none_fn_1(e: Err) -> None:
    if e:
        raise none_fn(1)  # ERR exceptions must derive from BaseException: 'None' cannot be raised


def if_isinstance_p_int_p_set_1(p: C | bool) -> int:
    if isinstance(p, int):
        p = 1


def if_isinstance_p_dict_p_set_c_1_if_isinstance_p_missing(p: C | list[int]) -> int:
    if isinstance(p, dict):
        p = C(1)
    if isinstance(p, missing):  # ERR name 'missing' is not defined  # ERR name 'missing' is not defined
        p = C(1)  # ERR incompatible type: 'C' is not assignable to 'list[int]'
    if isinstance(p):  # ERR 'isinstance()' with 1 positional argument is not supported by NatPy  # ERR 'isinstance()' with 1 positional argument is not supported by NatPy
        p = C(1)  # ERR incompatible type: 'C' is not assignable to 'list[int]'
    if isinstance(1, int):
        p = C(1)  # ERR incompatible type: 'C' is not assignable to 'list[int]'
    if -1:
        p = C(1)  # ERR incompatible type: 'C' is not assignable to 'list[int]'


def if_isinstance_p_d_p_set_c_1(p: C | str) -> int:
    if isinstance(p, D):
        p = C(1)


def type_c_1_make_call() -> None:
    y = type(C(1)).make()  # ERR 'make' cannot be called through a class value: call it on the instance, or write 'C.make(...)' for that class's own


def __main__() -> int:
    return 0


def orders_colors(cs: list[Color], a: Color, b: Color) -> None:
    print(sorted(Color))  # ERR '<' not supported between instances of 'Color' and 'Color': sorted()
    print(sorted(cs))  # ERR '<' not supported between instances of 'Color' and 'Color': sorted()
    print(min(cs))  # ERR '<' not supported between instances of 'Color' and 'Color': min()
    print(max(a, b))  # ERR '<' not supported between instances of 'Color' and 'Color': max()
    cs.sort()  # ERR '<' not supported between instances of 'Color' and 'Color': list.sort()


def returns_nothing(n: int) -> int | None:
    if n > 1:
        return  # ERR 'return' without a value in a function that returns 'int | None'
    return n


def nested_without_types() -> int:
    def inner(x, *, y=1) -> int:  # ERR parameter 'x' of nested def 'inner' has no type annotation  # ERR parameter 'y' of nested def
        return  # ERR 'return' without a value in a function that returns 'int'

    return 1


def dataclass_functions() -> None:
    test: Callable[[object], bool] = is_dataclass  # ERR 'is_dataclass' is worked out at compile time from the type of its argument
    print([asdict])  # ERR 'asdict' is worked out at compile time from the type of its argument


def calls_through_modules() -> None:
    print(typing.cast(int))  # ERR missing required argument 'val' of 'cast'
    print(list(builtins.zip()))  # ERR zip() takes one to five iterables (0 given)
    print((lambda s=(1, 2): s)())  # ERR unsupported default value expression


def generators_into_lambdas() -> None:
    f = lambda g: list(g)
    f(missing(x) for x in [1])  # ERR name 'missing' is not defined
    f(x.nope for x in [1])  # ERR 'int' object has no attribute 'nope'
