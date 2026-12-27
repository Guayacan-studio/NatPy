# natpy-test: kind=native-only expect=run
# natpy-flags: -fnative-numbers
# summary: -fnative-numbers beside what it leaves alone: a program's own overloads, integers compared with floats,
#   native integers and an IntEnum as operands
# exercises: 01-type-system/primitives.md
from __future__ import annotations

import math
from typing import overload
import cython
from enum import IntEnum


class L(IntEnum):
    A = 7


@overload
def ov(x: float) -> float: ...


@overload
def ov(x: int) -> int: ...


def ov(x: float | int) -> float | int:
    return x


def ints(a: int, b: int, x: float, n: cython.int) -> list[float]:
    p = divmod(a, b)
    q = divmod(x, 2.0)
    r = divmod(a, x)
    return [float(a // b), float(a % b), float(a ** b), 2 ** -1, a / x, x / a, a // x, a % x, x ** b, float(n // 2), float(n % 2), float(p[0]), q[0], r[1], float(pow(a, b)), pow(x, 2.0), float(L.A // 2), ov(1.5), float(ov(2)), math.sqrt(x), math.log(8.0, 2.0)]


def cmp(a: int, x: float) -> list[bool]:
    return [a < x, x >= a, a == x]


def others(x: float, n: cython.int, a: int) -> str:
    called = [math.floor(x), math.gcd(a, 4), math.factorial(a), math.isqrt(9)]
    return f"{called} {x * n} {n + x} {a | 1} {a << 2} {math.isnan(x)} {math.pow(x, 2)} {math.atan2(1, x) > 0}"


def test_native_numbers() -> None:
    assert others(1.5, 2, 2) == "[1, 2, 2, 3] 3.0 3.5 3 8 False 2.25 True"
    assert str(ints(7, 2, 4.0, 5)) == '[3.0, 1.0, 49.0, 0.5, 1.75, 0.5714285714285714, 1.0, 3.0, 16.0, 2.0, 1.0, 3.0, 2.0, 3.0, 49.0, 16.0, 3.0, 1.5, 2.0, 2.0, 3.0]'
    assert str(cmp(3, 3.5)) == '[True, True, False]'


def __main__() -> int:
    test_native_numbers()
    return 0
