from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Final


class Unit(Enum):
    MM = 1
    CM = 2


LIMIT: Final[int] = 7
names: list[str] = ["a"]


class Shape:
    __match_args__ = ("unit",)

    unit: Unit

    def __init__(self, unit: Unit = Unit.MM) -> None:
        self.unit = unit


class Circle(Shape):
    __match_args__ = ("r", "unit")

    r: int

    def __init__(self, r: int, unit: Unit = Unit.MM) -> None:
        super().__init__(unit)
        self.r = r


class Dot(Shape):
    pass


@dataclass
class Rect:
    w: int
    h: int
    area: int = field(default=0, init=False)

    def __post_init__(self) -> None:
        self.area = self.w * self.h


@dataclass
class Wide(Rect):
    label: str = ""


@dataclass
class Box[T]:
    item: T
