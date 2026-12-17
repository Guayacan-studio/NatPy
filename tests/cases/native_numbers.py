# natpy-test: kind=native-only expect=run
# natpy-flags: -fnative-numbers
# summary: -fnative-numbers -- every `float` and `int` operation of the module computes as on `cython.double` /
#   `cython.longlong`: `/`, `//`, `%`, `**`, `pow()`, `divmod()` and the stdlib `math` functions on a `float` follow
#   IEEE-754 (inf / nan, no ZeroDivisionError, ValueError or OverflowError), two `int`s keep true division and floor
#   `//` / `%` with ZeroDivisionError and wrap on `**`; types stay `float` / `int`, so a `list[float]` is still a
#   `list[float]`. Native-only: CPython raises where this module computes an IEEE value.
# exercises: 01-type-system/primitives.md, cli.md

from __future__ import annotations

import math


def div(a: float, b: float) -> float:
    return a / b


def idiv(a: int, b: int) -> float:
    return a / b


def collect(xs: list[float], d: float) -> list[float]:
    out: list[float] = []
    for x in xs:
        out.append(x / d)
    return out


def raises_zero(f: int) -> bool:
    try:
        if f == 0:
            print(7 // f)
        elif f == 1:
            print(7 % (f - 1))
        else:
            print(7 / (f - 2))
    except ZeroDivisionError:
        return True
    return False


def __main__() -> int:
    inf = math.inf
    assert div(1.0, 0.0) == inf
    assert div(-1.0, 0.0) == -inf
    assert math.isnan(div(0.0, 0.0))
    assert idiv(10, 4) == 2.5
    x = 7.5
    zero = 0.0
    assert x // zero == inf
    assert math.isnan(x % zero)
    assert (-7.5) % 2.0 == 0.5
    assert (-7.5) // 2.0 == -4.0
    assert zero ** -1.0 == inf
    assert math.isnan((-8.0) ** (1.0 / 3.0))
    assert pow(2.0, 0.5) == math.sqrt(2.0)
    q, r = divmod(7.5, 2.0)
    assert q == 3.0 and r == 1.5
    q, r = divmod(x, zero)
    assert math.isnan(r)
    x /= zero
    assert x == inf
    assert math.isnan(math.sqrt(-1.0))
    assert math.log(0.0) == -inf
    assert math.exp(1000.0) == inf
    assert math.isnan(math.acos(2.0))
    assert math.floor(2.5) == 2
    assert 7 // -2 == -4 and 7 % -2 == -1
    two = 2
    assert two ** 64 == 0
    assert two ** 63 == -9223372036854775807 - 1
    assert raises_zero(0) and raises_zero(1) and raises_zero(2)
    ys = collect([1.0, 2.0, -1.0], 0.0)
    assert ys[0] == inf and ys[1] == inf and ys[2] == -inf
    print("native numbers ok")
    return 0
