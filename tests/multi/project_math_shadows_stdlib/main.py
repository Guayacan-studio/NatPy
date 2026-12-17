from __future__ import annotations

import math


class Level:
    def __floor__(self) -> int:
        return 9


def total(xs: list[float]) -> float:
    s = 0.0
    for i in range(len(xs)):
        s += math.sqrt(xs[i])
    return s


def __main__() -> int:
    xs = [1.0, 4.0, 9.0]
    math.SINK.append(xs)
    print(total(xs), len(xs))
    print(math.floor(Level()))
    return 0
