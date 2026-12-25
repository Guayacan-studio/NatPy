# Expressions of no type, which only a module without other errors reports: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from collections.abc import Iterable
from cython.libc.stdint import uint8_t
from cython.libcpp import vector
from functools import wraps
from typing import Callable, ClassVar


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


class Err(Exception):
    pass


class Defaults[T]:
    f: int = 3
    k: ClassVar[int] = 1


def fn(a: int, b: str = "x") -> int:
    return a


def made[T]() -> T:
    raise Err()


def names_of_types() -> None:
    a = uint8_t  # ERR 'uint8_t' is a generic class: as a value it needs its type arguments, e.g. 'uint8_t[int]'
    b = vector  # ERR 'vector' is a generic class: as a value it needs its type arguments, e.g. 'vector[int]'
    d = Iterable  # ERR 'Iterable' is a generic class: as a value it needs its type arguments, e.g. 'Iterable[int]'


def attributes_of_a_generic_class() -> None:
    a = Defaults.f  # ERR the type of this expression is not known: it applies an operation its operands do not have
    b = Defaults.k  # ERR the type of this expression is not known: it applies an operation its operands do not have


def attributes_of_an_unbound_result() -> None:
    made().x = 3  # ERR 'T' object has no attribute 'x'


def displays_of_an_unbound_result(xs: list[int]) -> None:
    a = [made() for _ in xs]  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its
    b = {x: made() for x in xs}  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its


def deleted_elements() -> None:
    del fn[0]  # ERR a function is no operand of '[]': call it, or compare it with '=='


def method_attributes(c: C) -> None:
    a = c.m.x  # ERR 'Callable[[int], int]' object has no attribute 'x'
    b = fn.__doc__  # ERR the type of this expression is not known: it applies an operation its operands do not have


def displays_of_none(xs: list[int]) -> None:
    a = [None for _ in xs]
    b = {x: None for x in xs}
    c = {None: 1 for _ in xs}


def callable_of[T]() -> Callable[[T], T]:
    return lambda x: x


def calls_of_an_unbound_callable() -> None:
    callable_of()(1)  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its


def attributes_of_what_is_wrapped[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        print(C().m.x, func.nope)  # ERR 'Callable[[int], int]' object has no attribute 'x'  # ERR 'Callable[[list[object | None], dict[str, object | None]], R]' object has no attribute 'nope'
        return func(*args, **kwargs)

    return wrapper


def lambda_for_an_int(a: int = lambda x: 1, b: int = 2, *c: int) -> int:  # ERR incompatible type: a function is not assignable to 'int'
    return b


def leaves_out_the_lambda() -> None:
    lambda_for_an_int(b=3)
    a = C().m.x  # ERR 'Callable[[int], int]' object has no attribute 'x'


def __main__() -> int:
    return 0
