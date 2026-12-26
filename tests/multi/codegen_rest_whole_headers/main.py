from __future__ import annotations

import shapes


class Shape:
    n: int
    other: shapes.Shape

    def __init__(self, n: int) -> None:
        self.n = n
        self.other = shapes.Shape(n * 2)

    def __radd__(self, o: shapes.Shape) -> int:
        return o.n * 10 + self.n

    def __add__(self, o: Shape) -> int:
        return self.n + o.n


def __main__() -> int:
    a = Shape(1)
    assert shapes.Shape(3) + a == 31 and a + a == 2 and a.other + a == 21
    return 0
