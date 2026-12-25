from __future__ import annotations

from collections.abc import Callable, Iterable

import shapes
import shapes.names


class Box[T]:
    """Called like shapes.Box, and no relation of it."""

    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Square:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side


def values[T](xs: Iterable[T]) -> list[T]:
    return list(xs)


def __main__() -> int:
    area: Callable[[shapes.Square], int] = shapes.area
    print(area(shapes.Square(3)), shapes.names.label(shapes.Tag(4)), shapes.tagged(5).n)
    kind = shapes.Square
    print(kind.__name__, shapes.Square is Square)
    shapes.origin.x = 3
    print(shapes.origin.x, shapes.origin.y)
    print([shapes.Square(1)] < [shapes.Square(2)], Square(6).side)
    print(values(shapes.Box(7)), Box(8).v)
    return 0
