# Arguments and results that no overload, slot or native method takes: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import functools
import cython
from copy import deepcopy
from enum import Enum
from functools import partial
from typing import Callable, cast, overload
from cython.libcpp import vector, unordered_map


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


class Color(Enum):
    RED = 1
    GREEN = 2


def fn(a: int, b: str = "x") -> int:
    return a


def dbl(a: int) -> int:
    return a * 2


class Clash:
    @overload
    def m(self, a: int) -> int: ...
    @overload
    def m(self, a: str) -> int: ...
    def m(self, a: object) -> int:
        return 1


class HasPartial:
    def partial(self, a: int) -> int:
        return a


@overload
def int_overloads(a: int) -> int: ...
@overload
def int_overloads(a: str) -> int: ...
def int_overloads(a: object) -> int:
    return 1


def keyed_by_name[T, U](f: Callable[[T], U], a: T) -> dict[str, U]:
    return {}


def unlike_any_slot(functools: HasPartial, i: int, cbn: Callable[[int], int] | None, v: vector[Callable[[int], int]], m: unordered_map[cython.int, cython.int], ptr: cython.pointer[cython.int]) -> None:
    functools.partial(1)
    v.push_back(dbl)
    v.push_back(lambda q: q)
    m.insert(k=1, v=2)


def unlike_any_slot_rejected(functools: HasPartial, i: int, cbn: Callable[[int], int] | None, v: vector[Callable[[int], int]], m: unordered_map[cython.int, cython.int], ptr: cython.pointer[cython.int]) -> None:
    deepcopy.cache_info()  # ERR 'function' object has no attribute 'cache_info'
    a: Callable[[C], int | None] = int_overloads  # ERR no signature of 'int_overloads' matches Callable[[...], int | None]; available: (int) -> int, (str) -> int
    b: dict[int, int] = keyed_by_name(lambda q: q, 1)  # ERR cannot convert 'dict[str, int]' to 'dict[int, int]': type parameter 'K' of 'dict' is invariant: 'str' does not exactly match 'int'
    i.to_bytes(1, "big", True, 4)  # ERR to_bytes() takes at most 3 positional arguments (4 given)
    {"a": 1}.__getitem__()  # ERR missing required argument 'key' of '__getitem__'
    partial(cbn, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)
    partial(HasM, 1)  # ERR partial() needs a plain function, a class, a bound method or a 'Callable'-typed value as its first argument -- not a generic or overloaded function, a generator, a static or class method; wrap those in a lambda (functions-and-calls.md §12)  # ERR name 'HasM' is not defined
    m.insert(1)  # ERR 'cython.libcpp.unordered_map[cython.int, cython.int].insert' takes (k, v), in this order
    m.size(1)  # ERR 'cython.libcpp.unordered_map[cython.int, cython.int].size' takes no arguments
    m.insert(v=1, k=2)  # ERR 'cython.libcpp.unordered_map[cython.int, cython.int].insert' takes (k, v), in this order
    cython.cast(int, missing)  # ERR name 'missing' is not defined
    sorted(Color, key=missing)  # ERR name 'missing' is not defined
    sorted(Color, key=fn)  # ERR cannot convert 'Callable[[int, str], int]' to 'Callable[[Color], int]': it takes 2 parameters, the slot passes 1 (wrap it in a lambda to pass fewer)


class Pairs[T]:
    @overload
    def m(self, a: tuple[T, int]) -> int: ...
    @overload
    def m(self, a: str) -> int: ...
    def m(self, a: object) -> int:
        return 1

    def go(self, x: T) -> int:
        return self.m((x, 1)) + self.m((missing, 1))  # ERR name 'missing' is not defined


def __main__() -> int:
    return 0
