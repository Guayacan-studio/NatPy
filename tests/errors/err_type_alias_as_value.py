# natpy-test: kind=error expect=error error-stage=check
# summary: a `type` alias exists only at compile time: calling one (module-level or class-body) or reading an attribute through a module-level one is rejected, as CPython's TypeAliasType is not callable and has none of the class's attributes
# expect-error: 'Pt' is a type alias, which exists only at compile time: it cannot be called
# expect-error: 'Paint' is a type alias, which exists only at compile time: it is not a value
# expect-error: 'Grid.Cell' is a type alias, which exists only at compile time: it cannot be called
# expect-error: -- use 'Point' itself
from __future__ import annotations
from enum import Enum


class Point:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Color(Enum):
    RED = 1


type Pt = Point
type Paint = Color


class Grid:
    type Cell = Point
    type AP = Color


def __main__() -> int:
    p = Pt(1)
    c = Paint.RED
    q = Grid.Cell(2)
    ok = Grid.AP.RED
    return 0
