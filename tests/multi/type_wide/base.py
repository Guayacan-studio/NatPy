# `type_wide`: level 1 of a 3-level cross-module class hierarchy. `Shape`
# declares a virtual method `area()` and a `name` property (getter + setter).
# Its dotted module name is `"base"` under both CPython and NatPy.
from __future__ import annotations


class Shape:
    _name: str

    def __init__(self) -> None:
        self._name = "shape"

    @property
    def name(self) -> str:
        return self._name

    @name.setter
    def name(self, value: str) -> None:
        self._name = value

    def area(self) -> float:
        return 0.0
