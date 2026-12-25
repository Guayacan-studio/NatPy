from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from natpy import value_type
from shapes.names import Tag


@value_type
@dataclass
class Point:
    x: int
    y: int


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def __iter__(self) -> Iterator[T]:
        return iter([self.v])


class Square:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def __lt__(self, o: Square) -> bool:
        return self.side < o.side


origin: Point = Point(0, 0)


def area(s: Square) -> int:
    return s.side * s.side


def tagged(n: int) -> Tag:
    return Tag(n)
