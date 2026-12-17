# natpy-test: kind=error expect=error error-stage=check
# summary: an enum member holding an object or a tuple is rejected with the alternative to write (a dict keyed by the member, or a method switching on self)
# exercises: 01-type-system/value-vs-reference.md
# expect-error: must be assigned a constant int/str literal
# expect-error: keep those in a dict keyed by the member
from __future__ import annotations
from enum import Enum


class Shape:
    sides: int

    def __init__(self, sides: int) -> None:
        self.sides = sides


class Shapes(Enum):
    TRIANGLE = Shape(3)
    SQUARE = Shape(4)


def __main__() -> int:
    return 0
