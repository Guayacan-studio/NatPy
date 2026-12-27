from __future__ import annotations
from typing import Final
class E1(Exception):
    pass
class Box:
    items: list[int]
    def __init__(self) -> None:
        self.items = [1, 2]
def pick[T](a: T, b: T) -> T:
    return a
def wide(x: int | str) -> str:
    return str(x)
TABLE: Final[tuple[int, int, int]] = (4, 5, 6)
loose: tuple[int, int, int] = (7, 8, 9)
