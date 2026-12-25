# Methods of the native containers and the functions of `cython`: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
import cython as cy
from dataclasses import dataclass
from enum import IntEnum, StrEnum
from typing import cast
from cython import sizeof
from cython.libcpp import vector

from natpy import value_type, likely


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


class Mode(StrEnum):
    A = "a"


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v

    @classmethod
    def make(cls, v: T) -> Box[T]:
        return cls(v)

    @staticmethod
    def zero() -> int:
        return 0

    def conv[U](self, u: U) -> U:
        return u


@value_type
@dataclass
class V:
    a: int


def fn(a: int, b: str = "x") -> int:
    return a


def none_fn(a: int) -> None:
    pass


def vector_methods(v: vector[cython.int], xs: list[int], vc: vector[C], cn: C | None, i: int | None) -> None:
    vc.push_back(C(1))
    vc.push_back(D(1))
    v.begin().__add__(1)


def cython_functions(o: object, c: bool, it: int | None, ptr: cython.pointer[cython.int], vec: vector[cython.int], lv: Level) -> None:
    cast(tuple[int, ...], ())
    cast(tuple[int, ...] | None, ())
    cast(int, o if c else o)
    cy.cast(int, ptr)
    cy.cast(int, lv)
    cy.cast(cy.int, lv)
    cy.sizeof(C)
    cy.sizeof(vec)
    cy.address(vec[0])
    cy.address(vec)
    cy.offsetof(V, "a")
    cy.likely(True)


def vector_methods_rejected(v: vector[cython.int], xs: list[int], vc: vector[C], cn: C | None, i: int | None) -> None:
    v.push_back(None)  # ERR cannot assign None to a value of type 'int': its type is not nullable here (write 'int | None' on the target to allow None)
    v.push_back(missing)  # ERR name 'missing' is not defined
    v.push_back(fn)  # ERR incompatible type: 'Callable[[int, str], int]' is not assignable to 'cython.int'
    v.push_back(lambda: 1)  # ERR incompatible type: 'Callable[[], int]' is not assignable to 'cython.int'
    v.push_back(i)  # ERR cannot use a possibly-None value of type 'int | None' where 'int' (not nullable) is expected: narrow it first (e.g. 'assert x is not None')
    vc.push_back(cn)  # ERR cannot use a possibly-None value of type 'C | None' where 'C' (not nullable) is expected: narrow it first (e.g. 'assert x is not None')
    v.push_back(none_fn(1))  # ERR cannot assign None to a value of type 'int': its type is not nullable here (write 'int | None' on the target to allow None)  # ERR cannot assign None to a value of type 'cython.int': its type is not nullable here (write 'cython.int | None' on the target to allow None)
    v.push_back(k=1)  # ERR 'cython.libcpp.vector[cython.int].push_back' takes (x), in this order
    v.push_back(1, 2)  # ERR 'cython.libcpp.vector[cython.int].push_back' takes (x), in this order


def cython_functions_rejected(o: object, c: bool, it: int | None, ptr: cython.pointer[cython.int], vec: vector[cython.int], lv: Level) -> None:
    cast(C, ())  # ERR cast from 'tuple' to 'C': unrelated types -- neither is a sound variance conversion or a subtype of the other (generic-variance.md's static-only cast rule)
    cast(tuple[int, int], (1, "a"))  # ERR cast from 'tuple[int, str]' to 'tuple[int, int]': unrelated types -- neither is a sound variance conversion or a subtype of the other (generic-variance.md's static-only cast rule)
    cy.cast(float, ptr)  # ERR cython.cast converts a pointer only to or from an integer or another pointer, not 'float'
    cy.cast(int | None, ptr)  # ERR cython.cast converts a pointer only to or from an integer or another pointer, not 'int | None'
    cy.cast(cy.pointer[cy.int], it)  # ERR cython.cast converts a pointer only to or from an integer or another pointer, not 'int | None'
    cy.cast(cy.pointer[cy.int], 1.5)  # ERR cython.cast converts a pointer only to or from an integer or another pointer, not 'float'
    cy.cast(cy.pointer[cy.int], fn)  # ERR cython.cast converts a pointer only to or from an integer or another pointer, not 'a function'
    cy.cast(int, fn)  # ERR cython.cast to 'int' needs a number, not 'a function'
    cy.cast(int, Mode.A)  # ERR cython.cast to 'int' needs a number, not 'Mode'
    cy.cast(missing, 1)  # ERR unresolved type name 'missing'
    cy.sizeof(list[missing])  # ERR sizeof() of the generic class 'list' needs its type arguments  # ERR name 'missing' is not defined  # ERR unresolved type name 'missing'
    cy.sizeof(Box)  # ERR sizeof() of the generic class 'Box' needs its type arguments
    cy.address(C)  # ERR cython.address() takes the address of a variable, a field or an element, not of a temporary value
    cy.address(missing[0])  # ERR name 'missing' is not defined  # ERR cython.address() takes the address of a variable, a field or an element, not of a temporary value
    cy.address(1)  # ERR cython.address() takes the address of a variable, a field or an element, not of a temporary value
    cy.offsetof(missing, "a")  # ERR unresolved type name 'missing'
    likely(1)  # ERR likely() takes a bool condition, not 'int' (compare it explicitly)


def shadowed_cython(cy: int) -> None:
    cy.sizeof[int](1)  # ERR 'int' object has no attribute 'sizeof'  # ERR cannot call a value of no known type: annotate the variable or the display it comes from
    cy.sizeof(1)  # ERR 'int' object has no attribute 'sizeof'


def __main__() -> int:
    return 0
