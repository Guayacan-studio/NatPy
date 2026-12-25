from __future__ import annotations

import again
import kit.trace as trace
import kit.shapes
from again import Reader, Sized2, followed
from kit import shapes
from kit.shapes import SIZE, Numbers, Point, default_size
from own import redeclared
from pack import sub


@followed(text="a")
def one() -> int:
    return 1


@trace.traced(text="b")
def two() -> int:
    return 2


@again.followed(text="c")
def three() -> int:
    return 3


class Thing:
    def size(self) -> int:
        return 1


class SmallThing(Thing):
    pass


class DoubleReader(Reader):
    def read(self, p: Point) -> int:
        return p.x * 3


def is_sized(o: object) -> bool:
    return isinstance(o, Sized2)


def defaults(a: int = SIZE, b: int = shapes.Point(1).y, c: int = default_size()) -> str:
    return f"{a} {b} {c}"


def numbers() -> Numbers:
    yield 5
    yield 6


def __main__() -> int:
    a = one()
    b = two()
    c = three()
    print(a, b, c)
    print(is_sized(Thing()), is_sized(1), is_sized(SmallThing()))
    print(defaults())
    r: Reader = DoubleReader()
    print(r.read(Point(1)), kit.shapes.Point(1).x)
    print([n + 0 for n in numbers()])
    print(redeclared([1, 2]), sub.packed())
    return 0
