# Calls the checker gives no type, found by its last pass: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import array
import cython
import dataclasses
from collections.abc import Iterator
from typing import Protocol

from cython import double as cdouble
from natpy import value_type


class C:
    pass


class D:
    def count(self) -> int:
        return 1


def ordinary(a: int) -> int:
    return a


def calls(classes: list[type[C]]) -> None:
    a = cython.nope(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    b = Protocol(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    c = cdouble(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    d = value_type(C)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    e = classes[0]()  # ERR the type of this expression is not known: it applies an operation its operands do not have
    f = array.array[int].nope()  # ERR the type of this expression is not known: it applies an operation its operands do not have
    g = dataclasses.nope(1)  # ERR the type of this expression is not known: it applies an operation its operands do not have
    h = ordinary[0]  # ERR the type of this expression is not known: it applies an operation its operands do not have


def pairs(n: int) -> Iterator[tuple[int, str]]:
    yield (n, "a")


def lists(n: int) -> Iterator[list[int]]:
    yield [n]


def objects(n: int) -> Iterator[D]:
    yield D()


def generators_are_not_their_items() -> None:
    a = pairs(1).count(1)  # ERR 'Generator[tuple[int, str]]' object has no attribute 'count'
    b = pairs(1)[0]  # ERR 'Generator[tuple[int, str]]' object is not subscriptable
    c = lists(1)[0]  # ERR 'Generator[list[int]]' object is not subscriptable
    lists(1).append(1)  # ERR 'Generator[list[int]]' object has no attribute 'append'
    d = objects(1).count()  # ERR 'Generator[D]' object has no attribute 'count'


def describe[T](t: type[T]) -> int:
    return 1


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
