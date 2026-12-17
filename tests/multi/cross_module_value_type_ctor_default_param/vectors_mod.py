# Mirrors a real game's engine/vectors.py::Vector2F -- a @value_type
# dataclass consumed as a constructor-parameter default from another module.
from __future__ import annotations
from dataclasses import dataclass
from natpy import value_type


@dataclass(frozen=True)
@value_type
class Point2D:
    x: float
    y: float
