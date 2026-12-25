# Overload selection over arguments of every kind: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
from collections.abc import Iterable, Iterator
from enum import IntEnum
from typing import overload
from cython.libcpp import vector

from natpy import value_type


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


class D(C):
    pass


class Level(IntEnum):
    LOW = 1
    HIGH = 2


@overload
def exception_or_int(a: Exception) -> int: ...
@overload
def exception_or_int(a: int) -> int: ...
def exception_or_int(a: object) -> int:
    return 1


class It(Iterable[int]):
    def __iter__(self) -> Iterator[int]:
        return iter([1])


def iterables(n: int) -> Iterator[It]:
    yield It()


class E1(Exception):
    pass


@overload
def items_or_number(a: Iterable[It]) -> int: ...
@overload
def items_or_number(a: float) -> int: ...
@overload
def items_or_number(a: str) -> int: ...
def items_or_number(a: object) -> int:
    return 1


@overload
def optional_c_or_str(a: C | None) -> int: ...
@overload
def optional_c_or_str(a: str | None) -> int: ...
def optional_c_or_str(a: object) -> int:
    return 1


def selected_by_conversion(n: int, cn: C | None) -> None:
    exception_or_int(E1("a"))
    items_or_number(iterables(1))
    items_or_number(n or 0.5)
    items_or_number(Level.LOW)
    items_or_number(1)
    optional_c_or_str(None)
    optional_c_or_str(cn)
    optional_c_or_str(D(1))


def optional_exception(e: Exception | None, c: C | None = None) -> int:
    return 1


def nullable_upcasts() -> None:
    optional_exception(E1("a"))


@value_type
class VG[T]:
    a: T

    def __init__(self, a: T) -> None:
        self.a = a


@overload
def boxed(a: VG[int]) -> int: ...
@overload
def boxed(a: VG[str]) -> int: ...
def boxed(a: object) -> int:
    return 1


@overload
def vectors(a: vector[cython.int]) -> int: ...
@overload
def vectors(a: vector[cython.double]) -> int: ...
def vectors(a: object) -> int:
    return 1


def value_types_match_exactly(v: vector[cython.double], w: vector[cython.int]) -> None:
    boxed(VG("a"))
    boxed(VG(1))
    vectors(v)
    vectors(w)


class Ov:
    @overload
    def m(self, a: int) -> int: ...
    @overload
    def m(self, a: str) -> str: ...
    def m(self, a: object) -> object:
        return a


class OvB(Ov):
    pass


def overloads_through_the_class(o: Ov) -> None:
    Ov.m(o, 1)
    OvB.m(OvB(), "a")


xq: int = C.m(C(1), 1)


def selected_by_conversion_rejected(n: int, cn: C | None) -> None:
    exception_or_int(None)  # ERR no @overload of 'exception_or_int' accepts argument types (None)


def nullable_upcasts_rejected() -> None:
    optional_exception(C(1))  # ERR incompatible type: 'C' is not assignable to 'Exception'
    optional_exception(None, E1("a"))  # ERR incompatible type: 'E1' is not assignable to 'C'


def type_parameter_selects_none[T](x: T) -> None:
    exception_or_int(x)  # ERR no @overload of 'exception_or_int' accepts argument types (T)
    optional_c_or_str(x)  # ERR no @overload of 'optional_c_or_str' accepts argument types (T)


def overloads_through_the_class_rejected(o: Ov) -> None:
    Ov.m(o, 1.5)  # ERR no @overload of 'm' accepts argument types (float)
    Ov.m(missing, 1)  # ERR name 'missing' is not defined
    Ov.m(1, 1)  # ERR 'Ov.m(obj, ...)' needs an instance of 'Ov' as 'obj', not 'int'


class SO(Ov):
    def n(self) -> None:
        super().m(1)
        super().m("a")
        super().m(1.5)  # ERR no @overload of 'm' accepts argument types (float)
        super().m(1, 2)  # ERR no @overload of 'm' accepts argument types (int, int)
        Ov.m(self, 1)


def __main__() -> int:
    return 0
