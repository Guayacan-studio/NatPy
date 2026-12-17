# natpy-test: kind=case expect=run
# summary: a list[Callable[...]] can be declared, stored, called, searched and mutated -- list[T]'s virtual equality-using methods (count/index/remove/__contains__) instantiate for a std::function element type, comparing plain functions by identity like CPython
# exercises: 03-semantics/functions-and-calls.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


def twice(x: int) -> int:
    return x * 2


def thrice(x: int) -> int:
    return x * 3


def negate(x: int) -> int:
    return -x


def test_declare_store_and_call() -> None:
    fns: list[Callable[[int], int]] = []
    fns.append(twice)
    fns.append(thrice)
    total: int = 0
    for f in fns:
        total = total + f(3)
    assert total == 15


def test_contains_and_index() -> None:
    fns: list[Callable[[int], int]] = []
    fns.append(twice)
    fns.append(thrice)
    assert twice in fns
    assert negate not in fns
    assert fns.index(thrice) == 1


def test_count_and_remove() -> None:
    fns: list[Callable[[int], int]] = []
    fns.append(twice)
    fns.append(thrice)
    fns.append(twice)
    assert fns.count(twice) == 2
    fns.remove(twice)
    assert len(fns) == 2
    assert fns.count(twice) == 1
    remaining: Callable[[int], int] = fns[0]
    assert remaining(5) == 15


def test_callable_field_on_a_class() -> None:
    box: CallbackBox = CallbackBox()
    box.add(twice)
    box.add(thrice)
    assert box.run(2) == 10
    box.drop(twice)
    assert box.run(2) == 6


class CallbackBox:
    callbacks: list[Callable[[int], int]]

    def __init__(self) -> None:
        self.callbacks = []

    def add(self, cb: Callable[[int], int]) -> None:
        self.callbacks.append(cb)

    def drop(self, cb: Callable[[int], int]) -> None:
        self.callbacks.remove(cb)

    def run(self, v: int) -> int:
        total: int = 0
        for cb in self.callbacks:
            total = total + cb(v)
        return total


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_declare_store_and_call, test_declare_store_and_call.__name__)
    registry.add_test_method(test_contains_and_index, test_contains_and_index.__name__)
    registry.add_test_method(test_count_and_remove, test_count_and_remove.__name__)
    registry.add_test_method(test_callable_field_on_a_class, test_callable_field_on_a_class.__name__)
