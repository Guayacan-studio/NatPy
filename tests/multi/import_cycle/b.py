# The other half of the cycle: `b` imports `a`.
from __future__ import annotations
from a import a_value


def b_value() -> int:
    return a_value() + 1
