# Values in `Callable` slots, and conditional, boolean and formatted expressions of functions: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import functools
import array as am
from array import array
from collections.abc import Iterator
from typing import Callable, overload


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


def fn(a: int, b: str = "x") -> int:
    return a


def gen(n: int) -> Iterator[int]:
    yield n


class CG:
    def __call__[T](self, a: T) -> T:
        return a


class CO:
    def __call__(self, a: int) -> int:
        return a

    def two(self, a: int, b: int) -> int:
        return a

    def dflt(self, a: int, b: int = 1) -> int:
        return a

    def va(self, a: int, *b: int) -> int:
        return a

    def kw(self, a: int, **b: int) -> int:
        return a

    def no(self, a: int, b: int = 1) -> None:
        pass


@overload
def ovn(a: int) -> None: ...
@overload
def ovn(a: str) -> int: ...
def ovn(a: object) -> int | None:
    raise ValueError("unused")


def ggen[T](a: T) -> Iterator[T]:
    yield a


def gnone[T](a: T) -> None:
    pass


def app2[A, B2](f: Callable[[A], list[B2]], a: A) -> B2:
    return f(a)[0]


def app3[A, B2](f: Callable[[A], B2], a: A) -> B2:
    return f(a)


class HF:
    f: Callable[[int], int]
    d: dict[str, int]
    dn: dict[str, int] | None
    c: CO

    def __init__(self) -> None:
        self.f = lambda q: q
        self.d = {}
        self.dn = None
        self.c = CO()

    def go(self, xs: list[str]) -> list[str]:
        return sorted(xs, key=self.d.get)


def take_callable_int_none(a: Callable[[int], None]) -> int:
    return 1


def take_callable_int_object(a: Callable[[int], object]) -> int:
    return 1


def take_callable_int_int_int(a: Callable[[int, int], int]) -> int:
    return 1


def take_box_str(a: Box[str]) -> int:
    return 1


def case_take_callable_int_object_ggen() -> None:
    take_callable_int_object(ggen)


def case_take_callable_int_none_co_no(co: CO) -> None:
    take_callable_int_none(co.no)


def case_xs_sort_key_gen(xs: list[int]) -> None:
    xs.sort(key=gen)


def case_app3_lambda_q_z_for_z_in_q_1() -> None:
    y = app3(lambda q: (z for z in [q]), 1)


def case_take_callable_int_object_print() -> None:
    take_callable_int_object(print)  # ERR cannot convert 'Callable[[int], None]' to 'Callable[[int], object]': its result: a '-> None' result is None, which the non-nullable 'object' cannot hold (write 'object | None' to allow it)


def case_take_callable_int_int_int_len() -> None:
    take_callable_int_int_int(len)  # ERR 'len' is a compiler builtin with no declaration to take a reference to: it can only be passed where the expected argument type is known (a 'Callable[[T], U]' parameter or annotation) -- here, annotate the target or wrap it in a lambda, e.g. 'lambda x: len(x)'


def case_take_callable_int_none_cg() -> None:
    take_callable_int_none(CG())  # ERR incompatible type: 'CG' is not assignable to 'Callable[[int], None]'


def case_take_callable_int_object_gnone() -> None:
    take_callable_int_object(gnone)  # ERR cannot convert 'Callable[[int], None]' to 'Callable[[int], object]': its result: a '-> None' result is None, which the non-nullable 'object' cannot hold (write 'object | None' to allow it)


def case_take_callable_int_none_co_va(co: CO) -> None:
    take_callable_int_none(co.va)  # ERR 'va' collects *args or **kwargs, so it has no fixed Callable signature as a value -- wrap it in a lambda


def case_take_callable_int_none_co_kw(co: CO) -> None:
    take_callable_int_none(co.kw)  # ERR 'kw' collects *args or **kwargs, so it has no fixed Callable signature as a value -- wrap it in a lambda


def case_xs_sort_key_ovn(xs: list[int]) -> None:
    xs.sort(key=ovn)  # ERR no signature of 'ovn' matches Callable[[...], U]; available: (int) -> None, (str) -> int


def case_am_array_1() -> None:
    y = (am.array)(1)  # ERR array() requires a string-literal typecode as its first argument (e.g. array('b', ...)) -- the element width is a compile-time property, not a runtime one


def case_take_callable_int_none_lambda_1_0() -> None:
    take_callable_int_none([lambda: 1][0])  # ERR cannot convert 'Callable[[], int]' to 'Callable[[int], None]': it takes 0 parameters, the slot passes 1


def case_xs_sort_key_hf_dn_get(xs: list[int], hf: HF, dn: dict[str, int] | None) -> None:
    xs.sort(key=hf.dn.get)  # ERR cannot access attribute 'get' of a possibly-None value of type 'dict[str, int] | None': narrow it first ('if x is not None:' or 'assert x is not None')


def case_take_box_str_app2_lambda_q_1() -> None:
    take_box_str(app2(lambda q: [], 1))  # ERR cannot convert 'Callable[[int], list[B2]]' to 'Callable[[int], list[object]]': its result: type parameter 'T' of 'list' is invariant: 'B2' does not exactly match 'object'  # ERR incompatible type: 'object' is not assignable to 'Box[str]'


def case_functools_partial_fn_1_1() -> None:
    y = (functools.partial(fn, 1))(1)  # ERR a 'Callable[[], int]' value takes 0 arguments, 1 given


def case_tn_if_b_else_lambda_q_q_1(b: bool, tn: tuple[int, int] | None) -> None:
    y = (tn if b else [lambda q: q])(1)  # ERR calling a value that may be None: '_Sequence[int] | None'  # ERR '_Sequence[int]' object is not callable


def case_cbn_if_b_else_cbs(b: bool, cbn: Callable[[int], int] | None, cbs: Callable[[str], str]) -> None:
    x: Callable[[int], int] = cbn if b else cbs  # ERR value may be None: 'Callable[[int], int] | None' assigned to a non-nullable target of type 'Callable[[int], int]' (narrow it with 'is not None' first, or declare the target nullable)  # ERR cannot convert 'Callable[[int], int] | None' to 'Callable[[int], int]': a nullable 'Callable[[int], int]' cannot narrow to the non-nullable 'Callable[[int], int]'  # ERR cannot convert 'Callable[[str], str]' to 'Callable[[int], int]': its result: 'str' does not convert to 'int'


def case_list_if_b_else_tn(b: bool, tn: tuple[int, int] | None) -> None:
    x: Callable[[int], int] = list() if b else tn  # ERR value may be None: '_Sequence[int] | None' assigned to a non-nullable target of type 'Callable[[int], int]' (narrow it with 'is not None' first, or declare the target nullable)  # ERR incompatible type: 'list[int]' is not assignable to 'Callable[[int], int]'


def case_co_dflt_if_b_else_cbn(b: bool, co: CO, cbn: Callable[[int], int] | None) -> None:
    x: Callable[[int], int] = co.dflt if b else cbn  # ERR value may be None: 'Callable[[int], int] | None' assigned to a non-nullable target of type 'Callable[[int], int]' (narrow it with 'is not None' first, or declare the target nullable)  # ERR cannot convert 'Callable[[int, int], int]' to 'Callable[[int], int]': it takes 2 parameters, the slot passes 1 (wrap it in a lambda to pass fewer)  # ERR cannot convert 'Callable[[int], int] | None' to 'Callable[[int], int]': a nullable 'Callable[[int], int]' cannot narrow to the non-nullable 'Callable[[int], int]'


def case_a_lambda_q_q_if_b_else_a_lambda_q_q(b: bool) -> None:
    y = ('a', lambda q: q) if b else ('a', lambda q: q)  # ERR cannot infer the type of a lambda that is a branch next to another one: annotate the target, e.g. 'f: Callable[[int], int]'


def __main__() -> int:
    return 0
