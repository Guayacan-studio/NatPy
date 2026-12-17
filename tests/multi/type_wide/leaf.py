# `type_wide`: level 3 of the hierarchy. `Circle(Collider)` overrides the
# virtual methods `area()`/`perimeter()` and the inherited `name` property
# (getter + setter), adds its own `diameter` property, and inherits `middle`'s
# `collisions` property unchanged. Its dotted module name is `"leaf"`. It
# imports `circle_area` from the transitively-reachable `limits` module.
from __future__ import annotations
from middle import Collider
from limits import circle_area


class Circle(Collider):
    radius: float

    def __init__(self, radius: float) -> None:
        super().__init__()
        self.radius = radius

    @property
    def name(self) -> str:
        return "shape:" + self._name

    @name.setter
    def name(self, value: str) -> None:
        self._name = value

    @property
    def diameter(self) -> float:
        return 2.0 * self.radius

    @diameter.setter
    def diameter(self, value: float) -> None:
        self.radius = value / 2.0

    def area(self) -> float:
        return circle_area(self.radius)

    def perimeter(self) -> float:
        return 6.0 * self.radius
