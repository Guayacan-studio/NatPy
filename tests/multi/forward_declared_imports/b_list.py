# A list of a's class is a generic argument: `a.h` stays included.
from __future__ import annotations
from a import X


class ListHolder:
    items: list[X]

    def __init__(self) -> None:
        self.items = []

    def add(self, x: X) -> None:
        self.items.append(x)

    def total(self) -> int:
        t = 0
        for i in self.items:
            t += i.bump()
        return t
