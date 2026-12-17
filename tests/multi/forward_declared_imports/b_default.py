# A default argument naming a's class.
from __future__ import annotations
from a import X


def bump_or(x: X | None = None) -> int:
    if x is None:
        return -1
    return x.bump()


class Defaulted:
    def use(self, x: X | None = None) -> int:
        return bump_or(x)
