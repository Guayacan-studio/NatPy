# natpy-test: kind=error expect=error error-stage=check
# summary: operators between types that share no value: identity of a bool or an enum with another type, an enum plus a
#   nullable, sequences of different numbers seen through an interface, and a tuple whose items do not fit
# expect-error: 'is' compares object identity, which a value next to one of another type does not have
# expect-error: 'is not' compares object identity, which a value next to one of another type does not have
# expect-error: cannot apply operator '+' to a possibly-None value of type 'Money | None'
# expect-error: cannot compare 'list[int]' and '_Sequence[float]' with '=='
# expect-error: tuple element of type 'str' does not fit the '_VarTuple[int]'
from __future__ import annotations

from collections.abc import Sequence
from enum import Enum, IntEnum


class Color(Enum):
    RED = 1


class Bit(IntEnum):
    LOW = 1


class Money:
    def __radd__(self, n: int) -> int:
        return n


def f(m: Money | None, flag: bool, c: Color, xs: list[int], ys: Sequence[float], v: tuple[int, ...]) -> None:
    print(flag is c)
    print(m is not c)
    print(Bit.LOW + m)
    print(xs == ys)
    print(v + (1, "a"))


def __main__() -> int:
    f(None, True, Color.RED, [1], [1.0], (1,))
    return 0
