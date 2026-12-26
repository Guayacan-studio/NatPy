# natpy-test: kind=error expect=error error-stage=check
# summary: an object with a static, class or generic '__call__' is held to the Callable slot it is given to
# exercises: 03-semantics/functions-and-calls.md
# expect-error: cannot convert 'Callable[[int], int]' to 'Callable[[int, int], int]': it takes 1 parameter, the slot passes 2
# expect-error: 'Open' is not assignable to 'Callable[[int, int], int]'
from __future__ import annotations

from typing import Callable


class Static:
    @staticmethod
    def __call__(n: int) -> int:
        return n


class OfClass:
    @classmethod
    def __call__(cls, n: int) -> int:
        return n


class Open:
    def __call__[T](self, a: T, b: T) -> T:
        return a


def two(f: Callable[[int, int], int]) -> int:
    return f(1, 2)


def __main__() -> int:
    return two(Static()) + two(OfClass()) + two(Open())
