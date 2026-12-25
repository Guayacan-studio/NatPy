# Calls the checker gives no type, found by its last pass: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import array
import cython
import dataclasses
from collections.abc import Iterator
from functools import lru_cache
from typing import Callable, Protocol

from cython import double as cdouble
from cython.libcpp import unordered_set, vector
from natpy import value_type


class C:
    pass


class D:
    def count(self) -> int:
        return 1


class Plain:
    @lru_cache(maxsize=None)
    def slow(self, n: int) -> int:
        return n


class Cached:
    other: Plain

    def __init__(self) -> None:
        self.other = Plain()

    @lru_cache(maxsize=None)
    def slow(self, n: int) -> int:
        return n


def ordinary(a: int) -> int:
    return a


def same[T](x: T) -> T:
    return x


def describe[T](t: type[T]) -> int:
    return 1


def pairs(n: int) -> Iterator[tuple[int, str]]:
    yield (n, "a")


def lists(n: int) -> Iterator[list[int]]:
    yield [n]


def objects(n: int) -> Iterator[D]:
    yield D()


def numbers(n: int) -> Iterator[int]:
    yield n


def callables(n: int) -> Iterator[Callable[[int], int]]:
    yield ordinary


def take_bare(f: Callable) -> int:
    return 1


def calls(classes: list[type[C]]) -> None:
    a = cython.nope(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    b = Protocol(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    c = cdouble(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    d = value_type(C)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    e = classes[0]()  # ERR the type of this expression is not known: it applies an operation its operands do not have
    f = array.array[int].nope()  # ERR the type of this expression is not known: it applies an operation its operands do not have
    g = dataclasses.nope(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    h = ordinary[0]  # ERR the type of this expression is not known: it applies an operation its operands do not have


def generators_are_not_their_items() -> None:
    a = pairs(1).count(1)  # ERR 'Generator[tuple[int, str]]' object has no attribute 'count'
    b = pairs(1)[0]  # ERR 'Generator[tuple[int, str]]' object is not subscriptable
    c = lists(1)[0]  # ERR 'Generator[list[int]]' object is not subscriptable
    lists(1).append(1)  # ERR 'Generator[list[int]]' object has no attribute 'append'
    d = objects(1).count()  # ERR 'Generator[D]' object has no attribute 'count'
    callables(1)(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    g = numbers(1)
    e: Callable[[], int] = g.foo  # ERR 'Generator[int]' object has no attribute 'foo'


def members_nothing_has(v: vector[cython.int], s: unordered_set[cython.int], cs: list[Cached], bare: vector) -> None:
    n = None
    n.foo()  # ERR 'None' object has no attribute 'foo'
    v.nope()  # ERR 'cython.libcpp.vector[cython.int]' object has no attribute 'nope'
    v.begin().nope()  # ERR 'cython.libcpp.vector_iterator[cython.int]' object has no attribute 'nope'
    s.begin().nope()  # ERR 'cython.libcpp.unordered_set_iterator[cython.int]' object has no attribute 'nope'
    bare.push_back(1)  # ERR 'cython.libcpp.vector' object has no attribute 'push_back'
    cs[0].slow.cache_info()  # ERR 'Callable[[int], int]' object has no attribute 'cache_info'
    cs[0].other.slow.cache_info()  # ERR 'Callable[[int], int]' object has no attribute 'cache_info'
    cython.foo.cache_info()  # ERR the type of this expression is not known: it applies an operation its operands do not have
    f: Callable[[int], int] = (1, 2).index  # ERR 'tuple[int, int]' object has no attribute 'index'


def items_of_nothing_known(p: cython.pointer, d: dict) -> None:
    a = p[0]  # ERR 'cython.pointer' object is not subscriptable
    d.get("a")  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def lambdas_of_unknown_parameters() -> None:
    same(lambda q: q)  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type
    take_bare(lambda q: q)  # ERR incompatible type: a function is not assignable to 'Callable'
    f: Callable = lambda q: q  # ERR incompatible type: a function is not assignable to 'Callable'


def type_parameter_as_a_class_value[T](x: T) -> int:
    return describe(T)  # ERR 'T' is a type parameter, not a value


def type_parameter_values_are_not_callable[T](x: T) -> None:
    a = (x or x)(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    b = x(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def super_outside_a_class() -> None:
    super().nope()  # ERR the type of this expression is not known: it applies an operation its operands do not have
    super().__init__()  # ERR the type of this expression is not known: it applies an operation its operands do not have


outside: object = super().nope()  # ERR the type of this expression is not known: it applies an operation its operands do not have


def __main__() -> int:
    return 0
