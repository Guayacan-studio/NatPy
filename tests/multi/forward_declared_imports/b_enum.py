# An enum of a in a signature.
from __future__ import annotations
from a import X, Color


class Painter:
    x: X

    def __init__(self, x: X) -> None:
        self.x = x

    def paint(self, c: Color) -> int:
        return int(c) + self.x.bump()
