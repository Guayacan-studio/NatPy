# Generic calls, constructors and displays built for a slot: each line's exact diagnostics (testing.md §4)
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
from math import sqrt as msqrt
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


class Bd[X: C]:
    def __init__(self, a: X | None = None) -> None:
        pass


class Bc[X: (int, str)]:
    def __init__(self, a: X | None = None) -> None:
        pass


def wrapbox[T](a: T) -> list[Box[T]]:
    return [Box(a)]


def wrap[T](a: T) -> list[T]:
    return [a]


def mkk[T](a: T, **k: T) -> list[T]:
    return [a]


def gl[T](a: Iterable[T]) -> list[T]:
    return list(a)


def lcb[T, U](a: T, f: Callable[[T], U]) -> list[U]:
    return [f(a)]


def ncb[T](a: T, f: Callable[[T], T | None]) -> list[T]:
    return [a]


def ncb2[T](f: Callable[[int], T | None]) -> T | None:
    return f(1)


def tv[T](x: tuple[T, ...]) -> T | None:
    return None


def tll[T](x: list[list[T]]) -> T | None:
    return None


def tvl[T](x: tuple[list[T], ...]) -> T | None:
    return None


def tb[T](x: Box[T]) -> T | None:
    return None


def kwf(**k: int) -> int:
    return 1


@overload
def ovn(a: int) -> None: ...
@overload
def ovn(a: str) -> None: ...
def ovn(a: object) -> None:
    pass


def gen_t[T](a: T) -> Iterator[T]:
    yield a


def mk[T](*a: T) -> list[T]:
    return list(a)


def tnn[T](a: T) -> dict[T, T | None]:
    return {a: a}


def tll_ncb2_cn(cn: Callable[[int], None]) -> None:
    y = tll(ncb2(cn))  # ERR argument may be None: '_NoneType | None' passed to non-nullable parameter 'x' of type 'list[list[T]]' (narrow it with 'is not None' first, or declare the parameter nullable)  # ERR incompatible type: '_NoneType' is not assignable to 'list[list[T]]'


def wrap_tuple_1_empty_list() -> None:
    y = wrap(tuple((1, [])))


def tll_fn_if_true_else_none_fn() -> None:
    y = tll(fn if True else none_fn)  # ERR the branches are callables of different signatures ('Callable[[int, str], int]' and 'Callable[[int], None]') with no common Callable type -- annotate the target with a Callable type both fit


def tll_list_missing() -> None:
    y = tll(list([missing]))  # ERR name 'missing' is not defined  # ERR name 'missing' is not defined


def tb_set_1() -> None:
    y = tb(set([[1]]))  # ERR incompatible type: 'set[list[int]]' is not assignable to 'Box[T]'


def tll_star_missing() -> None:
    y = tll((*missing,))  # ERR cannot unpack a value of type '<unknown>' with '*' in a display: it has no known element type (expected an iterable such as list[T], tuple[...], set[T], dict[K, V], str, range or an Iterable[T])  # ERR name 'missing' is not defined


def tll_bc_call() -> None:
    y = tll(Bc())  # ERR incompatible type: 'Bc' is not assignable to 'list[list[T]]'


def wrap_kwf() -> None:
    y = wrap(kwf)  # ERR 'kwf' collects *args or **kwargs, so it has no fixed Callable signature to pass as a 'Callable[[dict[str, int]], int]' -- wrap it in a lambda


def wrap_otd(otd: type[D] | None) -> None:
    y = wrap(otd)


def tv_bd_call() -> None:
    y = tv([Bd()])  # ERR incompatible type: 'list[Bd]' is not assignable to '_VarTuple[T]'


def tll_box_call() -> None:
    y = tll(Box())  # ERR incompatible type: 'Box' is not assignable to 'list[list[T]]'  # ERR missing required argument 'v' of '__init__'


def tll_set_call() -> None:
    y = tll(set())  # ERR incompatible type: 'set' is not assignable to 'list[list[T]]'


def tv_0_star_cu(cu: cython.int) -> None:
    y = tv([0] * cu)  # ERR no matching operator overload for 'list * int': neither operand defines a compatible '__mul__'/'__rmul__'


def tv_0_star_1() -> None:
    y = tv([0] * [1])  # ERR no matching operator overload for 'list * list': neither operand defines a compatible '__mul__'/'__rmul__'


def wrap_set_on(on: set[int] | None) -> None:
    y = wrap(set(on))  # ERR cannot iterate over a possibly-None value of type 'set[int] | None': narrow it first ('if x is not None:' or 'assert x is not None')


def tv_1_or_2_1() -> None:
    y = tv((1 or 2, 1))


def tll_rn_none(rn: range | None) -> None:
    y = tll([rn, None])  # ERR incompatible type: a possibly-None element in a 'list[list[T]]' whose element type is not nullable  # ERR incompatible type: a possibly-None element in a 'list[list[T]]' whose element type is not nullable


def gl_mkk_1_b_set_2[T](b: T | None) -> None:
    y = gl(mkk(1, b=2))


def tll_ncb2_none1() -> None:
    y = tll(ncb2(none1))  # ERR argument may be None: 'T | None' passed to non-nullable parameter 'x' of type 'list[list[T]]' (narrow it with 'is not None' first, or declare the parameter nullable)  # ERR name 'none1' is not defined


def gl_mkk_1_pow_table() -> None:
    y = gl(mkk(1, **table))


def gl_lcb_1_lambda_q_q() -> None:
    y = gl(lcb(1, lambda q: q))


def tll_q_for_q_in_missing() -> None:
    y = tll((q for q in missing))  # ERR incompatible type: a generator expression is not assignable to 'list[list[T]]' (a generator is only an Iterable)  # ERR name 'missing' is not defined


def a_as_level[T](a: T) -> None:
    y: Level = a  # ERR incompatible type: 'T' is not assignable to 'Level'  # ERR incompatible type: 'T' is not assignable to 'Level'


def return_mk_call() -> Level:
    return mk()  # ERR incompatible type: 'list[T]' is not assignable to 'Level'  # ERR incompatible type: 'list[T]' is not assignable to 'Level'


def bl_as_level[BLx: Level](bl: BLx) -> None:
    y: Level = bl


def ie_as_level(ie: IntEnum) -> None:
    y: Level = ie  # ERR cannot assign 'IntEnum' to 'Level': it is a bare 'int', and the conversion only runs the other way -- a 'Level' IS a 'int', but not every 'int' is a 'Level' (write 'Level.<MEMBER>', or 'Level(<value>)' for a checked conversion)


def return_gen_t_1() -> Level:
    return gen_t(1)  # ERR incompatible type: 'Generator[int]' is not assignable to 'Level'  # ERR incompatible type: 'Generator[int]' is not assignable to 'Level'  # ERR incompatible type: a generator of 'int' is not assignable to 'Level' (a generator is only an Iterable)


def return_ncb2_none1() -> Level:
    return ncb2(none1)  # ERR cannot use a possibly-None value of type 'T | None' where 'Level' (not nullable) is expected: narrow it first (e.g. 'assert x is not None')  # ERR name 'none1' is not defined


def ovn_as_list_level() -> None:
    y: list[Level] = [ovn]  # ERR 'ovn' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it, annotate the target with the exact 'Callable[[...], R]' shape of one overload, or wrap the call in a lambda


def return_empty_list_if_true_else_1() -> list[Callable[[int], int | None]]:
    return [[] if True else [1]]  # ERR incompatible type: 'list[int]' is not assignable to 'Callable[[int], int | None]'


def a_missing_as_dict_str_list_int[T](a: T) -> None:
    y: dict[str, list[int]] = {"a": [missing]}  # ERR name 'missing' is not defined


def return_tnn_1() -> dict[str, list[int]]:
    return tnn(1)  # ERR cannot convert 'dict[int, int | None]' to 'dict[str, list[int]]': type parameter 'K' of 'dict' is invariant: 'int' does not exactly match 'str'


def return_set_tn(tn: tuple[int, None]) -> set[int | None]:
    return set(tn)  # ERR cannot convert 'set[object]' to 'set[int | None]': type parameter 'T' of 'set' is invariant: 'object' does not exactly match 'int | None'


def return_set_none[T]() -> T:
    return set([None])  # ERR incompatible type: 'set[_NoneType]' is not assignable to 'T'


def return_0_star_cu(cu: cython.int) -> type[C] | None:
    return [0] * cu  # ERR no matching operator overload for 'list * int': neither operand defines a compatible '__mul__'/'__rmul__'


def return_star_missing() -> type[C] | None:
    return (*missing,)  # ERR cannot unpack a value of type '<unknown>' with '*' in a display: it has no known element type (expected an iterable such as list[T], tuple[...], set[T], dict[K, V], str, range or an Iterable[T])  # ERR name 'missing' is not defined


def ovn_as_list_cython_double() -> None:
    y: list[cython.double] = [ovn]  # ERR 'ovn' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it, annotate the target with the exact 'Callable[[...], R]' shape of one overload, or wrap the call in a lambda


def return_list_star_ln2(ln2: list[int]) -> list[float]:
    return list(*(ln2,))


def return_list_missing_for_q_in_1() -> list[None]:
    return list([missing for q in [1]])  # ERR name 'missing' is not defined  # ERR name 'missing' is not defined


def return_wrapbox_1() -> list[C]:
    return wrapbox(1)  # ERR cannot convert 'list[Box[int]]' to 'list[C]': type parameter 'T' of 'list' is invariant: 'Box[int]' does not exactly match 'C'


def fn_if_true_else_none_fn_as_list_list_callable_empty_list() -> None:
    y: list[list[Callable[[], int]]] = [[fn if True else none_fn]]  # ERR cannot convert 'Callable[[int, str], int]' to 'Callable[[], int]': 'fn' takes 2 parameters, the slot passes 0  # ERR cannot convert 'Callable[[int], None]' to 'Callable[[], int]': 'none_fn' takes 1 parameter, the slot passes 0


def rn_none_as_list_list_t[T](rn: range | None) -> None:
    y: list[list[T]] = [[rn, None]]  # ERR incompatible type: 'range' is not assignable to 'T'  # ERR incompatible type: 'range' is not assignable to 'T'  # ERR incompatible type: a possibly-None element in a 'list[T]' whose element type is not nullable


def return_tnn_nn(nn: int | None) -> dict[int, int]:
    return tnn(nn)  # ERR cannot convert 'dict[int | None, int | None]' to 'dict[int, int]': type parameter 'K' of 'dict' is invariant: 'int | None' does not exactly match 'int'


def return_1_if_true_else_a[T](a: T) -> Iterable[object]:
    return 1 if True else "a"  # ERR incompatible type: 'int' is not assignable to '_Iterable[object]'


def fn_if_true_else_none_fn_as_list_tuple_int() -> None:
    y: list[tuple[int, ...]] = [fn if True else none_fn]  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to '_VarTuple[int]'


def bd_d_1_as_list_bd_object() -> None:
    y: list[Bd[object]] = [Bd(D(1))]  # ERR type argument 'object' does not satisfy the bound 'C' of type parameter 'X' of 'Bd'


def ovn_as_list_vector_cython_int() -> None:
    y: list[vector[cython.int]] = [ovn]  # ERR 'ovn' is declared with @overload and cannot be used as a value (functions-and-calls.md §11) -- call it, annotate the target with the exact 'Callable[[...], R]' shape of one overload, or wrap the call in a lambda


def __main__() -> int:
    return 0
