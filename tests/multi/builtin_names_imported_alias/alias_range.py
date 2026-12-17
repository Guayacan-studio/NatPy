from __future__ import annotations

from helpers import odd_range as range


def indexes(xs: list[int]) -> int:
    s = 0
    try:
        for i in range(len(xs)):
            s += xs[i]
    except IndexError:
        s += 1000
    return s
