# A generic class of a, instantiated with another of its classes.
from __future__ import annotations
from a import X, Box


class Boxed:
    box: Box[X]

    def __init__(self, x: X) -> None:
        self.box = Box(x)

    def unbox(self) -> X:
        return self.box.get()
