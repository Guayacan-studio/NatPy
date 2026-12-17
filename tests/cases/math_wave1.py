# natpy-test: kind=case expect=run
# summary: math module Wave 1 gap-closing functions (atan2/radians/degrees/isqrt/isclose), plus
#   the float32-overloaded functions used as plain values (bound to a name, a sorted() key, map())
#   and called with an IntEnum argument; `math.log` with a base raises CPython's exception per edge (base 1 divides
#   by log(1) == 0: ZeroDivisionError; a base or value <= 0: ValueError)
# exercises: 05-stdlib/modules.md §3 (Wave 1: math)

from __future__ import annotations
import math
from enum import IntEnum
from test_registry import ITestRegistry


def _approx(a: float, b: float) -> bool:
    return abs(a - b) < 1e-9


# ---- atan2 ----

def test_atan2() -> None:
    assert _approx(math.atan2(1.0, 1.0), 0.7853981633974483)
    assert _approx(math.atan2(1.0, -1.0), 2.356194490192345)
    assert _approx(math.atan2(-1.0, -1.0), -2.356194490192345)
    assert _approx(math.atan2(-1.0, 1.0), -0.7853981633974483)
    assert math.atan2(0.0, 0.0) == 0.0


# ---- radians / degrees ----

def test_radians_degrees() -> None:
    assert _approx(math.radians(180.0), math.pi)
    assert _approx(math.radians(0.0), 0.0)
    assert _approx(math.degrees(math.pi), 180.0)
    assert _approx(math.degrees(0.0), 0.0)

    # round trip
    x: float = 37.5
    assert _approx(math.degrees(math.radians(x)), x)


# ---- isqrt ----

def test_isqrt() -> None:
    assert math.isqrt(0) == 0
    assert math.isqrt(1) == 1
    assert math.isqrt(4) == 2
    assert math.isqrt(15) == 3
    assert math.isqrt(16) == 4

    big: int = 2 ** 62
    r: int = math.isqrt(big)
    assert r == 2147483648
    assert r * r <= big
    assert (r + 1) * (r + 1) > big

    # Well past the float64-mantissa exact-integer boundary (2**53):
    # `m` is floor(sqrt(int64_max)), so `m * m` is the largest perfect
    # square that still fits in an int64_t -- exactly where a naive
    # `static_cast<int64_t>(std::sqrt(double(n)))` (double rounding) is
    # most likely to be off by one, which isqrt()'s correction step must
    # catch.
    m: int = 3037000499
    assert math.isqrt(m * m) == m
    assert math.isqrt(m * m - 1) == m - 1

    try:
        math.isqrt(-1)
        assert False
    except ValueError:
        pass


# ---- isclose ----

def test_isclose() -> None:
    assert math.isclose(1.0, 1.0000000001)
    assert not math.isclose(1.0, 1.1)
    assert math.isclose(1.0, 1.09, rel_tol=0.1)
    assert math.isclose(0.0, 1e-10, abs_tol=1e-9)
    assert not math.isclose(0.0, 1e-10)
    assert math.isclose(0.0, 0.0)

    # `float("inf")`/`float("nan")` (string-parsing float()) aren't
    # supported by NatPy's `float()` intrinsic (numeric-primitive
    # arguments only) -- derive inf/nan from plain arithmetic instead,
    # which real CPython evaluates identically.
    inf: float = 1e308 * 10.0
    nan: float = inf - inf
    assert math.isclose(inf, inf)
    assert not math.isclose(nan, nan)
    assert not math.isclose(nan, 1.0)

    try:
        math.isclose(1.0, 1.0, rel_tol=-1.0)
        assert False
    except ValueError:
        pass


class _Level(IntEnum):
    LOW = 4
    HIGH = 9


def test_overloaded_functions_as_values() -> None:
    root = math.sqrt
    assert root(16.0) == 4.0
    assert sorted([-3.0, 1.0, -2.0], key=math.fabs) == [1.0, -2.0, -3.0]
    assert list(map(math.sqrt, [1.0, 4.0, 9.0])) == [1.0, 2.0, 3.0]
    assert math.sqrt(_Level.HIGH) == 3.0
    level = _Level.LOW
    assert math.log2(level) == 2.0


def _log_raises(x: float, base: float) -> str:
    try:
        math.log(x, base)
    except ZeroDivisionError:
        return "ZeroDivisionError"
    except ValueError:
        return "ValueError"
    return "none"


def test_log_base_errors() -> None:
    assert _log_raises(8.0, 1.0) == "ZeroDivisionError"
    assert _log_raises(1.0, 1.0) == "ZeroDivisionError"
    assert _log_raises(math.nan, 1.0) == "ZeroDivisionError"
    assert _log_raises(8.0, 0.0) == "ValueError"
    assert _log_raises(8.0, -2.0) == "ValueError"
    assert _log_raises(0.0, 1.0) == "ValueError"
    assert _log_raises(8.0, 2.0) == "none"
    assert math.log(8.0, 2.0) == 3.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_log_base_errors, test_log_base_errors.__name__)
    registry.add_test_method(test_overloaded_functions_as_values, test_overloaded_functions_as_values.__name__)
    registry.add_test_method(test_atan2, test_atan2.__name__)
    registry.add_test_method(test_radians_degrees, test_radians_degrees.__name__)
    registry.add_test_method(test_isqrt, test_isqrt.__name__)
    registry.add_test_method(test_isclose, test_isclose.__name__)
