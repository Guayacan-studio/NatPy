from __future__ import annotations

from helpers import six as len


def over_tuple(t: tuple[int, int, int]) -> int:
    s = 0
    try:
        for i in range(len(t)):
            s += t[i]
    except IndexError:
        s += 1000
    return s
