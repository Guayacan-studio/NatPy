# `type[X]` names the class's nested descriptor, which needs the class complete.
from __future__ import annotations
from a import X


def describe(t: type[X]) -> int:
    return 7
