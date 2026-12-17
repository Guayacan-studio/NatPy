# Defining module: dataclasses whose defaults reference this module's own names.
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Sequence


def base_width() -> int:
    return 12


class Style:
    weight: int

    def __init__(self, weight: int = 1) -> None:
        self.weight = weight


@dataclass(frozen=True)
class Cell:
    row: int
    col: int = 0


@dataclass
class Layout:
    name: str
    width: int = base_width()
    style: Style = Style(3)
    cells: list[Cell] = field(default_factory=list)
    tags: Sequence[str] = ("a", "b")
    visible: bool = True


def describe(prefix: str = "p", width: int = base_width(), suffix: str = "s") -> str:
    return prefix + str(width) + suffix
