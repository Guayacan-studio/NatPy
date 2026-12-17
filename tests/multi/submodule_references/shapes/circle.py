# A module one level inside the `shapes` namespace package.
from __future__ import annotations

UNIT: int = 1


class Circle:
    radius: int

    def __init__(self, radius: int) -> None:
        self.radius = radius

    def area(self) -> int:
        return 3 * self.radius * self.radius


def double(n: int) -> int:
    return n * 2
