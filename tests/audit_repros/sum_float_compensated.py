# sum() of floats: CPython 3.12+ uses Neumaier compensated summation; NatPy's builtins.sum adds naively.
# CPython prints: 1.0 1.0 0.30000000000000004
# NatPy prints:   0.9999999999999999 1.0 0.30000000000000004
# (stdlib builtins.py `sum`; it also takes no `start` argument.)
from __future__ import annotations
import math


def __main__() -> int:
    print(sum([0.1] * 10), math.fsum([0.1] * 10), sum([0.1, 0.2]))
    return 0
