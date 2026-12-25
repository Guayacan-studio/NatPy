from __future__ import annotations

from dataclasses import asdict, astuple, replace
from typing import Final

from kit import shapes
from kit.shapes import SIZE, Numbers, Point, Reader, default_size


class Reader:
    n: int = 3


SIZE: int = 4


def default_size() -> int:
    return 5


type Numbers[T] = list[T]


def replace(x: int) -> int:
    return x + 1


class asdict:
    n: int = 6


astuple: int = 7


class type[T]:
    pass


class UsesType:
    origin: Final[shapes.Point] = shapes.Point(1)

    def takes(self, x: type[UsesType]) -> int:
        return 1


def redeclared(x: Numbers[int]) -> list[int]:
    return [Reader().n, SIZE, default_size(), len(x), replace(1), asdict().n, astuple, UsesType().takes(type[UsesType]()),
            UsesType.origin.x]
