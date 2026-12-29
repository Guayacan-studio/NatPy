# natpy-test: kind=native-only expect=run
# summary: math's 64-bit integer boundary -- factorial, comb, perm, lcm and prod raise OverflowError where CPython's
#   arbitrary-precision int would return a big result -- plus the largest results that still fit
# exercises: runtime/python/natpy_stdlib/math.py

from __future__ import annotations
import math
from typing import Callable


def _overflows(f: Callable[[], int]) -> bool:
    try:
        f()
    except OverflowError:
        return True
    return False


def __main__() -> int:
    assert math.factorial(20) == 2432902008176640000
    assert _overflows(lambda: math.factorial(21))
    assert math.comb(62, 31) == 465428353255261088
    assert math.comb(66, 33) == 7219428434016265740
    assert _overflows(lambda: math.comb(67, 33))
    assert _overflows(lambda: math.comb(68, 34))
    assert math.perm(20, 20) == 2432902008176640000
    assert _overflows(lambda: math.perm(21, 21))
    assert math.lcm(4611686018427387904, 1) == 4611686018427387904
    assert _overflows(lambda: math.lcm(4611686018427387904, 3))
    assert math.prod([3037000499, 3037000499]) == 9223372030926249001
    assert _overflows(lambda: math.prod([3037000500, 3037000500]))
    assert math.gcd(9223372036854775807, 3) == 1
    return 0
