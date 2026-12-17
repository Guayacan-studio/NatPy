# `cross_module_final_value_type`: a module-level `Final[T]` constant where T
# is a @value_type class, read from an importing module. Regression coverage
# for a codegen bug where the cross-module read emitted `->` (handle access)
# instead of `.` (value access) because type_of_name() never resolved an
# imported module-level variable's real TypeCategory.
from __future__ import annotations
from dataclasses import dataclass
from typing import Final
from natpy import value_type


@value_type
@dataclass(frozen=True)
class Color:
    r: float
    g: float
    b: float


BLACK: Final[Color] = Color(0.0, 0.0, 0.0)
WHITE: Final[Color] = Color(1.0, 1.0, 1.0)
