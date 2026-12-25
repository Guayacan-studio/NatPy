# Re-exports a constant next to imports of other kinds and names.
from __future__ import annotations

import math
from pkg.flags import ON, LEVEL


def area(r: float) -> float:
    return math.pi * r * r if ON else 0.0
