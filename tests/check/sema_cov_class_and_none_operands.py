# Class values, exceptions and values of `None` in calls: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import functools
import math
import threading
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from functools import partial
from typing import Callable, ClassVar


class C:
    x: int

    def __init__(self, x: int = 0) -> None:
        self.x = x

    def m(self, a: int = 1) -> int:
        return a

    @staticmethod
    def s(a: int) -> int:
        return a

    @classmethod
    def make(cls) -> C:
        return C(1)


def fn(a: int, b: str = "x") -> int:
    return a


def none_fn(a: int) -> None:
    pass


def gen(n: int) -> Iterator[int]:
    yield n


def gent(n: int) -> Iterator[tuple[int, str]]:
    yield (n, "a")


def two[T](t: type[C], x: T) -> T:
    return x


def update(a: int) -> int:
    return a


def class_values_beside_parameters() -> None:
    two(C, 1)
    update(1)


class Kinds:
    k: type[C]
    table: ClassVar[list[Callable[[int], int]]] = []

    def __init__(self) -> None:
        self.k = C


def callees(h: Kinds, s: str, dc: dict[str, set[int]], ds: dict[str, int], *x: int) -> None:
    Kinds.table[0](1)
    dc.get("a", {1})
    ds.get("a", none_fn(1))
    g = gent(1)


class AbsM(ABC):
    @abstractmethod
    def m(self) -> int: ...
class ExcAbs(Exception, AbsM):
    pass


class Marker(ABC):
    pass


class Marked(Marker):
    pass


cc1: C = C(1)
at_module: int = C.m(cc1, 1)


def exceptional() -> None:
    Marker()


class One[T]:
    def __init__(self, x: str, f: Callable[[T], int]) -> None:
        pass


class Gn[T]:
    def __init__(self, x: Iterable[T], y: int) -> None:
        pass


def format_templates(c: C, d: dict[str, int], xs: list[int]) -> None:
    "{a}".format(**d)
    "{".format(1)
    "{0[1]}".format(xs)


def callees_rejected(h: Kinds, s: str, dc: dict[str, set[int]], ds: dict[str, int], *x: int) -> None:
    h.k[0](1)  # ERR 'type[C]' object is not subscriptable  # ERR cannot call a value of no known type: annotate the variable or the display it comes from
    threading.Event[int]()  # ERR 'threading.Event' takes no type arguments
    C.nope[int](1)  # ERR type object 'C' has no attribute 'nope'  # ERR cannot call a value of no known type: annotate the variable or the display it comes from
    ds.get("a", *x)  # ERR cannot spread '*' argument into 'get': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name
    dict.fromkeys([1], 2, 3)  # ERR type object 'dict' has no attribute 'fromkeys' in NatPy
    dict.fromkeys([1], value=3)  # ERR type object 'dict' has no attribute 'fromkeys' in NatPy
    g = gent(1)
    fn(*g)  # ERR cannot spread '*' argument into 'fn': only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name
    C(1).partial(1)  # ERR 'C' object has no attribute 'partial'
    math.partial(1)  # ERR module 'math' has no attribute 'partial'
    functools.reduce(1)  # ERR missing required argument 'iterable' of 'reduce'
    many2(*[1])  # ERR cannot spread '*' argument into this call: only a trailing '*args' parameter collects a '*expr' whose length is not known at compile time -- a fixed tuple can be spread once it has a name  # ERR name 'many2' is not defined


def exceptional_rejected() -> None:
    ExcAbs("a")  # ERR cannot instantiate abstract class 'ExcAbs': it does not implement the abstract method 'm'
    Marker(1)  # ERR 'Marker()' takes no arguments: neither 'Marker' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'Marker()'
    Marked(1)  # ERR 'Marked()' takes no arguments: neither 'Marked' nor any base class declares '__init__' (and it is not a @dataclass), so it is constructed as 'Marked()'


def arguments_missing(b: bool) -> None:
    One(lambda q: 1)  # ERR missing required argument 'f' of '__init__'
    Gn(gen(1))  # ERR missing required argument 'y' of '__init__'
    Gn([1])  # ERR missing required argument 'y' of '__init__'
    Gn(range(2))  # ERR missing required argument 'y' of '__init__'


def type_parameter_argument[T](x: list[T]) -> None:
    Gn(x)  # ERR missing required argument 'y' of '__init__'


def format_templates_rejected(c: C, d: dict[str, int], xs: list[int]) -> None:
    "{0[1234567890123456789012]}".format(xs)  # ERR subscript key of type 'str' is neither 'int' nor a 'SupportsIndex'/'slice' (unions.md §4)


def __main__() -> int:
    return 0
