from __future__ import annotations


def f(a: int, b: int = 1 + 2, c: int = 0) -> int:
    return a + b + c


class Base:
    x: int
    y: int

    def __init__(self, x: int = 2 * 3, y: int = 1) -> None:
        self.x = x
        self.y = y

    def m(self, p: int = 4 - 1, q: int = 0) -> int:
        return p + q
