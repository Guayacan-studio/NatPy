# natpy-test: kind=error expect=error
# summary: operators whose operands declare no method for them
# expect-error: bad operand type for unary -: 'Plain' defines no '__neg__'
# expect-error: bad operand type for unary ~: 'Plain' defines no '__invert__'
# expect-error: the @value_type 'Point' has no '__eq__', so its values cannot be compared with '=='
# expect-error: type parameter 'T' has conflicting inferred types 'int' and 'str'
# expect-error: cannot convert 'list[str]' to 'list[int]': type parameter 'T' of 'list' is invariant: 'str' does not exactly match 'int'
from __future__ import annotations

from natpy import value_type
from typing import Callable


class Plain:
    pass


@value_type
class Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


def same[T](x: list[T], y: list[T]) -> T:
    return x[0]


def apply[T](f: Callable[[T], int], x: T) -> T:
    return x


def length(s: str) -> int:
    return len(s)


def use(a: Plain, p: Point, q: Point, ints: list[int], texts: list[str]) -> None:
    b = -a
    c = ~a
    print(p == q)
    same(ints, texts)
    apply(length, 1)


def __main__() -> int:
    return 0
