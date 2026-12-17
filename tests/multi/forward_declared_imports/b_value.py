# A value type of a in a signature, next to a reference to one of its classes.
from __future__ import annotations
from a import X, Pt


class Mover:
    x: X

    def __init__(self, x: X) -> None:
        self.x = x

    def shift(self, p: Pt) -> Pt:
        return Pt(p.x + self.x.bump(), p.y)
