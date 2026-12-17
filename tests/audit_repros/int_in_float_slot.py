# A float-annotated slot that receives an int keeps the int in CPython; NatPy stores a float, so str()/repr differ.
# The same for max()/min() mixing int and float (NatPy's result is a float).
# CPython prints: 4 3 2
# NatPy prints:   4.0 3.0 2.0
from __future__ import annotations


class R:
    h: float

    def __init__(self, h: float) -> None:
        self.h = h


def __main__() -> int:
    x: float = 3
    print(R(4).h, x, max(2, 1.5))
    return 0
