# natpy-test: kind=error expect=error error-stage=check
# summary: the members of an enum are constants, so its class has no constructor; two values of one class have no reflected operator
# expect-error: enum class 'Level' cannot declare '__init__': its members are constants, which nothing constructs
# expect-error: no matching operator overload for 'Meters + Meters'
from __future__ import annotations

from enum import Enum

from natpy import value_type


class Level(Enum):
    LOW = 1

    def __init__(self, v: int) -> None:
        print(v)


@value_type
class Meters:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __radd__(self, o: Meters) -> int:
        return self.n + o.n


def __main__() -> int:
    print(Level.LOW)
    return Meters(1) + Meters(2)
