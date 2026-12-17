# `type_wide`: level 2 of the hierarchy. `Collider(Shape)` inherits the base
# `name` property unchanged, adds its own `collisions` property (getter +
# setter) and a virtual `perimeter()`. Its dotted module name is `"middle"`.
from __future__ import annotations
from base import Shape


class Collider(Shape):
    _collisions: int

    def __init__(self) -> None:
        super().__init__()
        self._collisions = 0

    @property
    def collisions(self) -> int:
        return self._collisions

    @collisions.setter
    def collisions(self, value: int) -> None:
        self._collisions = value

    def perimeter(self) -> float:
        return 0.0
