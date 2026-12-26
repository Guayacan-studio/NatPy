# Builtins, stdlib intrinsics and native functions called in every shape: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import functools as ft
import cython
from array import array
from collections.abc import Iterator
from dataclasses import asdict, astuple, is_dataclass, replace
from copy import deepcopy
from functools import lru_cache, partial
from natpy import likely
from cython import cast as ccast
from typing import ClassVar, Protocol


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


class HasM(Protocol):
    def m(self, a: int = 1) -> int: ...


def fn(a: int, b: str = "x") -> int:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


class CC:
    def __call__(self, a: int) -> int:
        return a

    def __int__(self) -> int:
        return 1

    def __float__(self) -> float:
        return 1.0

    def __abs__(self) -> int:
        return 1

    def __round__(self, n: int = 0) -> int:
        return 1

    def __trunc__(self) -> int:
        return 1

    def __index__(self) -> int:
        return 1

    def __divmod__(self, o: CC) -> int:
        return 1


@lru_cache(maxsize=None)
def cf(a: int) -> int:
    return a


class LC:
    @lru_cache
    def im(self, a: int) -> int:
        return a


def case_likely_nb(nb: cython.bint) -> None:
    y = likely(nb)


def case_is_dataclass_cf() -> None:
    y = is_dataclass(cf)


def case_is_dataclass_lc() -> None:
    y = is_dataclass(LC)


def case_t2_index_x_ni(ni: cython.int, t2: tuple[int, str]) -> None:
    y = t2.index('x', ni)


def case_array_d1_m_a_1(d1: D) -> None:
    y = array(d1.m, a=1)  # ERR array() takes no keyword arguments


def case_likely_ni(ni: cython.int) -> None:
    y = likely(ni)  # ERR likely() takes a bool condition, not 'cython.int' (compare it explicitly)


def case_replace_cf() -> None:
    y = replace(cf)  # ERR replace() argument must be a @dataclass instance


def case_likely_missing() -> None:
    y = likely(missing)  # ERR name 'missing' is not defined


def case_likely_cn(cn: C | None) -> None:
    y = likely(cn)  # ERR likely() takes a bool condition, not 'C' (compare it explicitly)


def case_asdict_cc(cc: CC) -> None:
    y = asdict(cc)  # ERR asdict() argument must be a @dataclass instance


def case_asdict_cf() -> None:
    y = asdict(cf)  # ERR asdict() argument must be a @dataclass instance


def case_int_c_fn(c: C) -> None:
    y = int(c, fn)  # ERR int() with an explicit base takes a non-nullable str and an int base


def case_int_c_fl(c: C, fl: float) -> None:
    y = int(c, fl)  # ERR int() with an explicit base takes a non-nullable str and an int base


def case_bytes_set() -> None:
    y = bytes(set())  # ERR no @overload of '__init__' accepts argument types (set)


def case_len_gen_1() -> None:
    y = len(gen(1))  # ERR len() argument must be a builtin container or a class defining '__len__'


def case_min_fl_spread_xs(xs: list[int], fl: float) -> None:
    y = min(fl, *xs)  # ERR '<' not supported between instances of 'object' and 'object': min() compares the elements themselves -- pass 'key=' to order them by a field, or give 'object' an '__lt__' (or '@dataclass(order=True)')


def case_astuple_hasm() -> None:
    y = astuple(HasM)  # ERR astuple() argument must be a @dataclass instance


def case_d_pop_1_unpacked_d(d: dict[str, int]) -> None:
    y = d.pop(1, **d)  # ERR cannot spread '**' argument into 'pop': a call-site '**expr' spread can only be collected into a '**kwargs' parameter (its keys aren't known at compile time)


def case_deepcopy_spread_xs(xs: list[int]) -> None:
    y = deepcopy(*xs)  # ERR cannot spread '*' argument into this call: only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name  # ERR deepcopy() does not support type '' -- only primitives, str, list/dict/set/frozenset/tuple of supported types, and @dataclass instances with supported fields are deep-copyable


def case_partial_hasm() -> None:
    y = partial(HasM)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)


def case_round_x_fn() -> None:
    y = round('x', fn)  # ERR round() argument must be a numeric primitive or a class defining '__round__', not 'str'


def case_likely_a_k_1() -> None:
    y = likely('a', k=1)  # ERR likely() takes exactly one positional bool argument


def case_is_dataclass_1_1() -> None:
    y = is_dataclass(1, 1)  # ERR is_dataclass() takes exactly 1 argument (2 given)


def case_astuple_ft_reduce() -> None:
    y = astuple(ft.reduce)  # ERR astuple() argument must be a @dataclass instance


def case_ccast_a_1_b_2(b: bool) -> None:
    y = ccast('a', 1, b=2)  # ERR cast() takes exactly 2 arguments: a type and a value


def case_sum_list_str() -> None:
    y = sum(list[str], [])  # ERR incompatible type: 'type[list[str]]' is not assignable to '_Iterable[list[object]]'  # ERR type argument 'list' is not a member of the constraint set of type parameter 'T' of 'sum' -- must be one of (int, float)


def case_t2_index_1_2_3_4(t2: tuple[int, str]) -> None:
    y = t2.index(1, 2, 3, 4)  # ERR 'tuple.index' takes a value and optional start/stop positions


def case_tuple_int_cc_1(cc: CC) -> None:
    y = tuple[int, ...](cc, 1)  # ERR too many positional arguments to '__init__': expected at most 1, got 2


def __main__() -> int:
    return 0
