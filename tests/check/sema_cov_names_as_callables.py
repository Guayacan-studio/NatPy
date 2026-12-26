# Names and class values that no `Callable` or `type[T]` slot takes: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import copy as cp
from typing import Callable, Protocol


class C:
    kind: type[C]

    def __init__(self) -> None:
        self.kind = C


class Shape(Protocol):
    def area(self) -> int: ...


def gen(n: int) -> list[int]:
    return [n]


def call(f: Callable[[int], int]) -> None:
    pass


def build(f: Callable[[], C]) -> C:
    return f()


def class_names(xs: list[object]) -> None:
    build(C)
    make: Callable[[], C] = C


def builtins_without_a_function() -> None:
    call(next)  # ERR the builtin 'next' is no value here: wrap the call in a lambda
    call(divmod)  # ERR the builtin 'divmod' is no value here: wrap the call in a lambda
    o: object = pow  # ERR the builtin 'pow' is no value here: wrap the call in a lambda


def modules() -> None:
    call(cp)  # ERR 'cp' is a module, not a value (modules.md §2)


def class_values(c: C) -> None:
    call(c.kind)  # ERR incompatible type: 'type[C]' is not assignable to 'Callable[[int], int]': a class value constructs nothing, only a class's own name does
    call(Shape)  # ERR incompatible type: 'type[Shape]' is not assignable to 'Callable[[int], int]'
    call(object)  # ERR incompatible type: 'type' is not assignable to 'Callable[[int], int]'


def __main__() -> int:
    return 0
