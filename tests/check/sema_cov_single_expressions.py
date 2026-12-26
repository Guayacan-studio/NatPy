# Displays, comparisons and conversions of single expressions: each line's exact diagnostics (testing.md §4)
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


def mk[T](*a: T) -> list[T]:
    return list(a)


class Glue:
    __emit_cpp__("int raw = 1;")


class Bare:
    __emit_cpp__("int raw = 1;")


def td2[X](t: type[X]) -> None:
    pass


def pick2[T](a: list[T]) -> list[T]:
    return a


def fn1(a: int) -> int:
    return a


class Named:
    def nm(self) -> int:
        return 1


class PB(Named, Protocol):
    def q(self) -> int: ...


class PV(ValueError, Protocol):
    def q(self) -> int: ...


@final
class M2(ABC):
    @abstractmethod
    def ab(self) -> int: ...


def lcb2[T, U](a: T, f: Callable[[T], U]) -> list[U]:
    return [f(a)]


class Q0:
    def q(self) -> int:
        return 1


def tpb[X: PB](a: X) -> int:
    return a.q()


class Hc:
    k: ClassVar[type[Err]] = Err


def tpv[X: PV](a: X) -> int:
    return a.q()


class U7:
    @property
    def m(self) -> int:
        return 1


def quiet[X: HasM](a: X) -> int:
    return 4


klass: type = C


class Sequence2[T]:
    pass


class U5:
    m: int = 1


def isinstance_1_frozenset() -> None:
    y = isinstance({1}, frozenset)


def isinstance_frozenset_1_set() -> None:
    y = isinstance(frozenset([1]), set)


def g2_set_gen_1_y_set_isinstance_g2_int() -> None:
    g2 = gen(1)
    y = isinstance(g2, int)


def math_call() -> None:
    y = math()  # ERR 'math' is a module, which cannot be called


def mk_1_as_list_float() -> None:
    y: list[float] = mk(1)  # ERR cannot convert 'list[int]' to 'list[float]': type parameter 'T' of 'list' is invariant: 'int' does not exactly match 'float'


def fn_none_if_c_else_fn_1(c: bool) -> None:
    y = (fn, None) if c else (fn, 1)


def gen_1_none_if_c_else_gen_2_1(c: bool) -> None:
    y = (gen(1), None) if c else (gen(2), 1)


def td2_t[T](t: type[T]) -> None:
    td2(t)


def pick2_1_pick2() -> None:
    y = pick2([1])[pick2]  # ERR subscript key of type 'function' is neither 'int' nor a 'SupportsIndex'/'slice' (unions.md §4)


def xs_lambda_q_q(xs: list[int]) -> None:
    y = xs[lambda q: q]  # ERR subscript key of type 'function' is neither 'int' nor a 'SupportsIndex'/'slice' (unions.md §4)


def table_pick2() -> None:
    y = table[pick2]  # ERR incompatible key type: 'function' is not assignable to 'str'


def fd_fn1(fd: dict[Callable[[int], int], int]) -> None:
    y = fd[fn1]


def lcb2_1_fn1_as_list_float() -> None:
    y: list[float] = lcb2(1, fn1)


def lcb2_1_lambda_q_missing_as_list_float() -> None:
    y: list[float] = lcb2(1, lambda q: missing)  # ERR cannot convert 'list[object]' to 'list[float]': type parameter 'T' of 'list' is invariant: 'object' does not exactly match 'float'  # ERR name 'missing' is not defined


def tuple_1_star_2_as_tuple_float() -> None:
    y: tuple[float, ...] = tuple((1, *[2]))  # ERR cannot convert '_VarTuple[int]' to '_VarTuple[float]': '_VarTuple' is @final, so no view subclass can be synthesized for it


def lcb2_1_lambda_q_q_as_list_float() -> None:
    y: list[float] = lcb2(1, lambda q: q)


def tpb_q0_call() -> None:
    tpb(Q0())


def x_set_1_x_set_max_empty_list_empty_list() -> None:
    x = 1
    x = max([], [])  # ERR incompatible type: 'list' is not assignable to 'int'


def isinstance_l1_missing_int(l1: list[int]) -> None:
    y = isinstance(l1, missing[int])  # ERR unresolved type name 'missing'


def raise_hc_k() -> None:
    raise Hc.k  # ERR exceptions must derive from BaseException: 'type[Err]' cannot be raised


def tpv_q0_call() -> None:
    tpv(Q0())


def m2_call_ab_call() -> None:
    M2().ab()  # ERR cannot instantiate abstract class 'M2': it does not implement the abstract method 'ab'


def f_fn() -> None:
    y = f"{fn}"


def nn_as_none(nn: int | None) -> None:
    y: None = nn  # ERR incompatible type: 'int | None' is not assignable to 'None'


def tuple_star_1_as_list_int() -> None:
    y: list[int] = tuple([*[1]])  # ERR incompatible type: '_VarTuple[int]' is not assignable to 'list[int]'


def o_object_set_c_1_print_quiet_u7_call() -> None:
    o: object = C(1)
    print(quiet(U7()))


def plus_99999999999999999999_as_cython_ulong() -> None:
    y: cython.ulong = +99999999999999999999  # ERR integer literal 99999999999999999999 is out of range for 'cython.ulong' (32 bits, its width on Windows); write a value it holds, or cython.cast() to wrap it explicitly


def d_dict_callable_int_int_int_set_fn1_2() -> None:
    d: dict[Callable[[int], int], int] = {fn1: 2}


def k_type_c_set_c_print_isinstance_o_int_k() -> None:
    k: type[C] = C
    print(isinstance(o, (int, k)))  # ERR name 'o' is not defined  # ERR 'k' is a variable here: isinstance()'s class tuple names its classes, so test a class held in a variable in a call of its own


def x_set_1_y_tuple_tuple_tuple_tuple_tuple_tuple_tuple_tupl() -> None:
    x = (((((((((((1,),),),),),),),),),),)
    y: tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[str]]]]]]]]]]] = x  # ERR incompatible type: 'tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[int]]]]]]]]]]]' is not assignable to 'tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[tuple[str]]]]]]]]]]]'


def def_g_x_none_minus_gt_none_x_set_1_g_none() -> None:
    def g(x: None) -> None:
        x = 1  # ERR incompatible type: 'int' is not assignable to 'None'
    g(None)


def t_type_c_set_c_f_callable_int_c_set_t_if_c_else_c() -> None:
    t: type[C] = C
    f: Callable[[int], C] = t if c else C  # ERR name 'c' is not defined


def print_isinstance_o_missing() -> None:
    print(isinstance(o, missing))  # ERR name 'o' is not defined  # ERR name 'missing' is not defined


def a_sequence2_int_set_1() -> None:
    a: Sequence2[int] = [1]  # ERR incompatible type: 'list[int]' is not assignable to 'Sequence2[int]'


def min_empty_dict_empty_dict_key_set_len() -> None:
    y = min([{}, {}], key=len)


def print_quiet_u5_call() -> None:
    print(quiet(U5()))


def c_1_as_none() -> None:
    y: None = C(1)  # ERR incompatible type: 'C' is not assignable to 'None'


def print_isinstance_o_klass_int() -> None:
    print(isinstance(o, (klass, int)))  # ERR name 'o' is not defined  # ERR 'klass' is a variable here: isinstance()'s class tuple names its classes, so test a class held in a variable in a call of its own


def __main__() -> int:
    return 0
