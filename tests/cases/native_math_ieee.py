# natpy-test: kind=native-only expect=run
# summary: a native scalar's `math` is <cmath>'s and CPython's float keeps its errors -- `math.sqrt(-1.0)` on a
#   `cython.double` or a `cython.float` is NaN (no domain check, a noexcept overload of its own) while on a Python
#   `float` it raises ValueError, and the same for the domain and range edges of log/log2/log10/log1p, asin/acos,
#   acosh/atanh, exp/exp2/expm1, sinh/cosh, sin/cos/tan, pow and fmod; each overload reached by `import math`,
#   `from math import sqrt` and as a Callable value (the `float` one where no slot picks). The mechanism is general:
#   a user `@overload` with a body of its own (a free function and a method), and overloads whose parameters are
#   the same C++ type (`cython.double` and `float`, explicit and union-expanded) emitted under distinct C++ names.
#   Self-checked: `cython` is not importable under CPython, so this cannot be a differential fixture.
# exercises: 03-semantics/functions-and-calls.md, 01-type-system/primitives.md, 05-stdlib/scope-triage.md

from __future__ import annotations

import math
from math import sqrt
from typing import Callable, overload

import cython

INF: float = math.inf


def _value_error(f: Callable[[], float], message: str = "math domain error") -> bool:
    try:
        f()
    except ValueError as e:
        return str(e) == message
    return False


NONNEG_4: str = "expected a nonnegative input, got -4.0"
NONNEG_1: str = "expected a nonnegative input, got -1.0"


def _zero_division_error(f: Callable[[], float]) -> bool:
    try:
        f()
    except ZeroDivisionError:
        return True
    return False


def _overflow_error(f: Callable[[], float]) -> bool:
    try:
        f()
    except OverflowError as e:
        return str(e) == "math range error"
    return False


def sqrt_three_ways() -> None:
    d: cython.double = -1.0
    s: cython.float = -1.0
    p: float = -1.0
    # cython.double: its own overload, NaN and still 8 bytes.
    r = math.sqrt(d)
    assert math.isnan(r)
    assert cython.sizeof(r) == 8
    assert math.isnan(sqrt(d))
    # cython.float: NaN in 4 bytes.
    r32 = math.sqrt(s)
    assert r32 != r32
    assert cython.sizeof(r32) == 4
    # A Python float keeps CPython's ValueError, whatever spelling reaches it.
    assert _value_error(lambda: math.sqrt(p), NONNEG_1)
    assert _value_error(lambda: math.sqrt(-1.0), NONNEG_1)
    assert _value_error(lambda: sqrt(p), NONNEG_1)
    assert _value_error(lambda: math.sqrt(-1), NONNEG_1)
    # In range every overload agrees.
    four: cython.double = 16.0
    assert math.sqrt(four) == 4.0 and sqrt(four) == 4.0
    assert math.sqrt(cython.cast(cython.float, 2.25)) == 1.5
    assert math.sqrt(16.0) == 4.0


def domain_edges() -> None:
    zero: cython.double = 0.0
    neg: cython.double = -1.0
    two: cython.double = 2.0
    one: cython.double = 1.0
    big: cython.double = 1000.0
    inf: cython.double = INF
    assert math.log(zero) == -INF
    assert math.isnan(math.log(neg))
    assert math.log(two, 1.0) == INF
    assert math.log2(zero) == -INF and math.log10(zero) == -INF
    assert math.isnan(math.log2(neg)) and math.isnan(math.log10(neg))
    assert math.log1p(neg) == -INF
    assert math.isnan(math.asin(two)) and math.isnan(math.acos(two))
    assert math.isnan(math.acosh(zero))
    assert math.atanh(one) == INF
    assert math.exp(big) == INF and math.exp2(big * 2.0) == INF and math.expm1(big) == INF
    assert math.sinh(big) == INF and math.cosh(big) == INF
    assert math.isnan(math.sin(inf)) and math.isnan(math.cos(inf)) and math.isnan(math.tan(inf))
    assert math.isnan(math.pow(neg * 8.0, 0.5))
    assert math.pow(zero, -1.0) == INF
    assert math.isnan(math.fmod(one, zero)) and math.isnan(math.fmod(inf, one))
    # float32 overloads: the same edges, in 4 bytes.
    z32: cython.float = 0.0
    n32: cython.float = -1.0
    assert math.log(z32) == -INF and cython.sizeof(math.log(z32)) == 4
    assert math.isnan(math.acos(n32 * 2.0))
    assert math.exp(z32 + 1000.0) == INF
    assert math.isnan(math.pow(n32, 0.5))
    # The Python float overloads keep CPython's errors.
    assert _value_error(lambda: math.log(0.0), "expected a positive input, got 0.0")
    # Base 1: CPython divides by log(1) == 0.
    assert _zero_division_error(lambda: math.log(2.0, 1.0))
    assert _value_error(lambda: math.log(2.0, 0.0), "expected a positive input, got 0.0")
    assert _value_error(lambda: math.log(2.0, -2.0), "expected a positive input, got -2.0")
    assert _value_error(lambda: math.log10(-1.0), "expected a positive input, got -1.0")
    assert _value_error(lambda: math.acos(2.0), "expected a number in range from -1 up to 1, got 2.0")
    assert _value_error(lambda: math.atanh(1.0), "expected a number between -1 and 1, got 1.0")
    assert _value_error(lambda: math.sin(INF), "expected a finite input, got inf")
    assert _value_error(lambda: math.fmod(1.0, 0.0))
    assert _value_error(lambda: math.pow(-8.0, 0.5))
    assert _overflow_error(lambda: math.exp(1000.0))
    assert _overflow_error(lambda: math.cosh(1000.0))


def function_values() -> None:
    d: cython.double = -4.0
    native: Callable[[cython.double], cython.double] = sqrt
    assert math.isnan(native(d))
    native32: Callable[[cython.float], cython.float] = math.sqrt
    assert math.isnan(native32(cython.cast(cython.float, -4.0)))
    python: Callable[[float], float] = sqrt
    assert _value_error(lambda: python(-4.0), NONNEG_4)
    assert python(9.0) == 3.0
    # Where no slot picks one, the value is CPython's `(float) -> float`.
    plain = math.sqrt
    assert _value_error(lambda: plain(-4.0), NONNEG_4)


# A user overload set: the `cython.double` overload has a body of its own and its C++ parameter is the `float`
# overload's, so it is emitted under its own C++ name.
@overload
def clamp_unit(x: cython.double) -> cython.double:
    if x < 1.0:
        return x
    return 1.0
@overload
def clamp_unit(x: float) -> float: ...
def clamp_unit(x: cython.double | float) -> cython.double | float:
    if x > 1.0:
        raise ValueError("math domain error")
    return x


# A union parameter over the same C++ type expands into two overloads sharing one body.
def doubled(x: cython.double | float) -> float:
    return x * 2.0


class Gauge:
    reading: float

    def __init__(self) -> None:
        self.reading = 0.0

    # A method's float32 overload with a body of its own: it saturates instead of raising.
    @overload
    def push(self, v: cython.float) -> float:
        if v > 100.0:
            v = 100.0
        self.reading = v
        return self.reading
    @overload
    def push(self, v: float) -> float: ...
    def push(self, v: cython.float | float) -> float:
        if v > 100.0:
            raise ValueError("math domain error")
        self.reading = v
        return self.reading


def user_overloads() -> None:
    d: cython.double = 7.0
    assert clamp_unit(d) == 1.0
    assert cython.sizeof(clamp_unit(d)) == 8
    assert _value_error(lambda: clamp_unit(7.0))
    assert clamp_unit(0.5) == 0.5
    pick_native: Callable[[cython.double], cython.double] = clamp_unit
    pick_python: Callable[[float], float] = clamp_unit
    assert pick_native(d) == 1.0
    assert _value_error(lambda: pick_python(7.0))
    assert doubled(d) == 14.0 and doubled(1.5) == 3.0
    g = Gauge()
    f32: cython.float = 250.0
    assert g.push(f32) == 100.0
    assert g.push(42.0) == 42.0
    assert _value_error(lambda: g.push(250.0))


def __main__() -> int:
    sqrt_three_ways()
    domain_edges()
    function_values()
    user_overloads()
    print("native math ieee ok")
    return 0
