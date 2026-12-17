# Module-level `Final` tuples of literals (lowered to `inline constexpr`) read by an importing module.
from __future__ import annotations
from typing import Final

STATIONS: Final = ((-1.0, 0.0), (-0.45, 1.0), (0.45, 1.0), (1.0, 0.0))
CROSS: Final = ((0.0, 1.0), (1.0, 0.0))
SIZES: Final = (3, 5, 8)
ORIGIN: Final = (0.0, 0.0)
CORNERS: Final = len(STATIONS) * len(CROSS)


def norm2(p: tuple[float, float] = ORIGIN) -> float:
    return p[0] * p[0] + p[1] * p[1]


def size_at(i: int) -> int:
    return SIZES[i]


class Probe:
    origin: tuple[float, float]

    def __init__(self, origin: tuple[float, float] = ORIGIN) -> None:
        self.origin = origin

    def dist2(self, to: tuple[float, float] = ORIGIN) -> float:
        dx = self.origin[0] - to[0]
        dy = self.origin[1] - to[1]
        return dx * dx + dy * dy
