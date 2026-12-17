from __future__ import annotations

from helpers import SHARED, grow_shared
from helpers import make as list


def shared_not_fresh() -> int:
    # `list(0)` is `make(0)`, the shared list: it grows under this function's feet.
    xs = list(0)
    grow_shared()
    xs[0] = 99
    return xs[1]


def report() -> str:
    return f"{shared_not_fresh()} {SHARED[0]} {len(SHARED)}"
