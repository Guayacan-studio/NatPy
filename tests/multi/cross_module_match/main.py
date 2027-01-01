from __future__ import annotations

import shapes
from shapes import LIMIT, Box, Circle, Rect, Shape, Unit, Wide
from shapes import Dot as Point


def shape(s: Shape) -> str:
    match s:
        case Circle(0):
            return "nothing"
        case Circle(r, Unit.CM):
            return f"{r} cm"
        case shapes.Circle(r, shapes.Unit.MM):
            return f"{r} mm"
        case Point(Unit.CM):
            return "cm dot"
        case Shape(unit):
            return unit.name


def rect(o: object) -> str:
    match o:
        case Wide(w, h, "big"):
            return f"big {w} {h}"
        case Rect(1, h, area=a):
            return f"thin {h} {a}"
        case Rect(w, _):
            return f"rect {w}"
        case shapes.LIMIT:
            return "limit"
        case int():
            return "int"
        case _:
            return "?"


def unboxed(b: Box[str]) -> str:
    match b:
        case shapes.Box("x"):
            return "ex"
        case Box(item):
            return item


def length(u: Unit) -> int:
    match u:
        case Unit.MM:
            return 1
        case shapes.Unit.CM:
            return 10


def first() -> str:
    match shapes.names:
        case [one]:
            return one
        case _:
            return ""


def __main__() -> int:
    for s in [Circle(0), Circle(2, Unit.CM), Circle(3), Point(Unit.CM), Point(), Shape()]:
        print(shape(s))
    print(rect(Wide(1, 2, "big")), rect(Rect(1, 5)), rect(Rect(4, 5)), rect(LIMIT), rect(8), rect("s"))
    print(unboxed(Box("x")), unboxed(Box("y")), length(Unit.MM), length(Unit.CM), first())
    return 0
