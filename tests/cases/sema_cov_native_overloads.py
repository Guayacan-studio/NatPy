# natpy-test: kind=native-only expect=run
# summary: overloads told apart by 'cython.*' types only, inside a container and with no Python type among them, and a
#   generator, an override and a return of native scalars
# exercises: 03-semantics/functions-and-calls.md, 01-type-system/primitives.md
from __future__ import annotations

from collections.abc import Iterator
from typing import overload

import cython

from test_registry import ITestRegistry


@overload
def of_list(a: list[cython.int]) -> int:
    return 5


@overload
def of_list(a: list[str]) -> int: ...
def of_list(a: list[str]) -> int:
    return 1


@overload
def of_scalar(a: cython.longlong) -> int:
    return 5


@overload
def of_scalar(a: cython.long) -> int:
    return 6


@overload
def of_scalar(a: str) -> int: ...
def of_scalar(a: str) -> int:
    return 1


def test_overloads_of_native_types() -> None:
    numbers: list[cython.int] = []
    assert of_list(numbers) == 5 and of_list(["a"]) == 1
    n: cython.longlong = 3
    assert of_scalar(n) == 5 and of_scalar("a") == 1


def natives() -> Iterator[cython.int]:
    x: cython.int = 3
    yield x


class Python:
    def one(self) -> int:
        return 1

    def two(self) -> cython.longlong:
        return 1


class Native(Python):
    def one(self) -> cython.longlong:
        return 2

    def two(self) -> int:
        return 3


def test_native_results() -> None:
    assert [int(n) for n in natives()] == [3]
    p: Python = Native()
    assert p.one() == 2 and p.two() == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_overloads_of_native_types, test_overloads_of_native_types.__name__)
    registry.add_test_method(test_native_results, test_native_results.__name__)
