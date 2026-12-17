# Entry module: subclass a base class imported from another module and override
# its method. Exercises cross-module inheritance and vtable emission.
from __future__ import annotations
from base_shape import Shape

class Circle(Shape):
    radius: float

    def __init__(self, radius: float) -> None:
        self.radius = radius

    def area(self) -> float:
        return self.radius * self.radius

c: Circle = Circle(2.0)

def __main__() -> int:
    assert c.area() == 4.0

    base: Shape = c            # upcast to the base
    assert base.area() == 4.0  # virtual dispatch still reaches Circle.area
    return 0
