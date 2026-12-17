# `cross_module_inheritance`: the base class lives here; the subclass is in
# another module and overrides its virtual method.
from __future__ import annotations


class Shape:
    def area(self) -> float:
        return 0.0
