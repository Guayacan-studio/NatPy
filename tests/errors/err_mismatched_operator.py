# natpy-test: kind=error expect=error
# summary: '+' between two types with no matching dunder overload
# expect-error: operator
from __future__ import annotations


class Vector:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Scale:
    factor: float

    def __init__(self, f: float) -> None:
        self.factor = f


v: Vector = Vector(5)
s: Scale = Scale(2.0)
result: Vector = v + s   # no __add__(self, Scale): no matching overload
