# natpy-test: kind=error expect=error error-stage=check
# summary: dereferencing a `T | None` without narrowing it first is rejected -- attribute read and
#          write, method call, subscript, iteration, len(), arithmetic/ordering/membership/unary
#          operators, augmented assignment and calling a nullable Callable (each would crash at run time)
# exercises: 01-type-system/nullability.md
# expect-error: cannot access attribute 'v' of a possibly-None value
# expect-error: cannot assign attribute 'v' of a possibly-None value
# expect-error: cannot call method 'get' on a possibly-None value
# expect-error: cannot subscript a possibly-None value
# expect-error: cannot iterate over a possibly-None value
# expect-error: cannot take len() of a possibly-None value
# expect-error: cannot apply operator '+' to a possibly-None value
# expect-error: cannot apply unary operator to a possibly-None value
# expect-error: cannot order a possibly-None value
# expect-error: cannot test membership in a possibly-None value
# expect-error: cannot call a possibly-None value
# expect-error: narrow it first
from __future__ import annotations

from typing import Callable


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v


def read_attr(b: Box | None) -> int:
    return b.v


def write_attr(b: Box | None) -> None:
    b.v = 3


def call_method(b: Box | None) -> int:
    return b.get()


def subscript(xs: list[int] | None) -> int:
    return xs[0]


def iterate(xs: list[int] | None) -> int:
    total = 0
    for x in xs:
        total += x
    return total


def length(xs: list[int] | None) -> int:
    return len(xs)


def add(n: int | None) -> int:
    return n + 1


def right_operand(n: int | None) -> int:
    return 1 + n


def negate(n: int | None) -> int:
    return -n


def order(n: int | None) -> bool:
    return n > 0


def member(d: dict[str, int] | None) -> bool:
    return "a" in d


def augment(n: int | None) -> int:
    n += 1
    return 0


def call_callable(f: Callable[[int], int] | None) -> int:
    return f(1)


def __main__() -> int:
    return 0
