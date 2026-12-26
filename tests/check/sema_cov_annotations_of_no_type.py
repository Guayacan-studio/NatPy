# Annotations that name a module, a function or a `Callable` without a result, and what two bases or two overloads disagree on.
from __future__ import annotations

import collections
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable
from typing import overload


class A:
    pass


def of_module(a: collections[int]) -> None:  # ERR 'collections' takes no type arguments
    pass


def of_function(a: of_module[int]) -> None:  # ERR 'of_module' takes no type arguments
    pass


def no_result(a: Callable[()]) -> None:  # ERR 'Callable' names no result here
    pass


def no_result_either(a: Callable[[]]) -> None:  # ERR 'Callable' names no result here
    pass


class Generic1[T](ABC):
    @abstractmethod
    def g(self, x: Iterable[A]) -> T: ...


class Takes[T](ABC):
    @abstractmethod
    def g(self, x: T) -> A: ...


class Plain(ABC):
    @abstractmethod
    def g(self, x: list[A]) -> A: ...


class Returns[T](Generic1[T], Plain):  # ERR the first does not return what the second does
    pass


class Given[T](Plain, Takes[T]):  # ERR the first does not take the second's 'x'
    pass


@overload
def bodied(p: dict[str, int]) -> int:  # ERR only an overload whose parameters name a 'cython.*' type may have a body of its own
    return 1
@overload
def bodied(p: dict[str, str]) -> int: ...
def bodied(p: dict[str, int] | dict[str, str]) -> int:
    return 1


def __main__() -> int:
    return 0
