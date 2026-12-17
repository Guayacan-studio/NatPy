# `cross_module_value_type`: a @value_type dataclass defined in one module and
# consumed (by value) from another.
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True)
@value_type
class Point2D:
    x: float
    y: float
