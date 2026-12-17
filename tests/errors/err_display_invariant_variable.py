# natpy-test: kind=error expect=error error-stage=check
# summary: a list[int] variable never converts into list[float] (invariance); only a display retargets
# expect-error: invariant
from __future__ import annotations

def total(xs: list[float]) -> float:
    return 0.0


def __main__() -> int:
    ints: list[int] = [1, 2]
    total(ints)
    return 0
