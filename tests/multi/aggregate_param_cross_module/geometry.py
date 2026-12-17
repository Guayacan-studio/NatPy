from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


@dataclass(frozen=True)
@value_type
class Vec:
    x: float
    y: float
    z: float


type Span = tuple[int, int]
type Triangle = tuple[Vec, Vec, Vec]

ORIGIN: Vec = Vec(1.0, 1.0, 1.0)


def perimeter_x(t: Triangle) -> float:
    return t[0].x + t[1].x + t[2].x


def move_origin_then_read(v: Vec) -> float:
    global ORIGIN
    ORIGIN = Vec(50.0, 50.0, 50.0)
    return v.x * 2.0


def widen(s: Span) -> Span:
    s = (s[0] - 1, s[1] + 1)
    return s


class Meter:
    def measure(self, v: Vec, s: Span) -> float:
        return v.x + float(s[0])
