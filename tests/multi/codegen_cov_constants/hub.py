from __future__ import annotations

from collections.abc import Callable

from sizes import NAMED, PAIR as TWOSOME, TWO, names, step, twice


def apply(f: Callable[[int], int] = twice, n: int = step, m: int = 1) -> int:
    return f(n) - m


def area(w: int = TWO, h: int = 3) -> int:
    return w * h


def count(xs: list[int] = names, n: int = 1) -> int:
    return len(xs) + n
