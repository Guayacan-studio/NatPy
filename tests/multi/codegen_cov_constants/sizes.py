from __future__ import annotations

from collections.abc import Callable
from typing import Final

ONE: Final = 1
TWO: Final = ONE + ONE
SCALE: Final[float] = 3
HALF: Final = SCALE * 0.5
PAIR: Final[tuple[int, float]] = (TWO, HALF)
NAMED: Final[tuple[str, int, int]] = ("a", 1, 2)
OPEN: tuple[int, int] = (3, 4)
names: list[int] = [5]
step: int = 4


def twice(n: int) -> int:
    return n * 2


def apply(f: Callable[[int], int] = twice, n: int = step, m: int = 1) -> int:
    return f(n) + m


def area(w: int = TWO, h: int = 3) -> int:
    return w * h


def scaled(k: float = HALF, p: tuple[int, float] = PAIR, n: int = 1) -> str:
    return f"{k} {p} {n}"


def count(xs: list[int] = names, n: int = 1) -> int:
    return len(xs) + n
