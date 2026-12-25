# A class-body `Final[T]` constant of a @value_type, defined here and read
# from an importing module. Regression coverage for two things at once: the
# constant lowering to a real `static inline const` class member rather than
# per-instance field storage, and the cross-module read emitting `.` (value
# access) rather than `->` -- the same hazard tests/multi/
# cross_module_final_value_type covers for a MODULE-level Final constant.
from __future__ import annotations
from dataclasses import dataclass
from typing import Final
from natpy import value_type


@value_type
@dataclass(frozen=True)
class Color:
    r: float = 0.0
    g: float = 0.0
    b: float = 0.0
    a: float = 1.0


@value_type
@dataclass(frozen=True)
class Fade:
    start: Color
    end: Color


class Colors:
    gray: Final[Color] = Color(0.5, 0.5, 0.5, 1.0)
    white: Final[Color] = Color(1.0, 1.0, 1.0, 1.0)
    black: Final[Color] = Color(0.0, 0.0, 0.0, 1.0)


class Limits:
    max_items: Final[int] = 1073741823
    epsilon: Final[float] = 0.25


def own_module_read() -> float:
    # Same-module read of the same constants, for contrast with main.py's
    # cross-module one.
    return Colors.gray.r + Limits.epsilon
