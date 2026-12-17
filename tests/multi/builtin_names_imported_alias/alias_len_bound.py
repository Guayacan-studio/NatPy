from __future__ import annotations

from helpers import five as len


def bound_in_loop(xs: list[int]) -> int:
    s = 0
    try:
        for i in range(len(xs)):
            s += xs[i]
    except IndexError:
        s += 1000
    return s


def bound_hoisted(xs: list[int]) -> int:
    s = 0
    n = len(xs)
    try:
        for i in range(n):
            s += xs[i]
    except IndexError:
        s += 1000
    return s
