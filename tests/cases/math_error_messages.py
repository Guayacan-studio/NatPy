# natpy-test: kind=case expect=run
# summary: the text of every `math` exception is CPython 3.14's, compared through `str(e)`: the per-function domain
#   messages of `math_1` with the argument as `repr(float)` (sqrt "expected a nonnegative input, got -2.0", log/log2/
#   log10 and log's base "expected a positive input, got 0.0", asin/acos, acosh, atanh, log1p, sin/cos/tan of an
#   infinity), the ones that kept "math domain error" (pow, fmod, remainder) and "math range error" (exp, exp2,
#   expm1, sinh, cosh, pow, ldexp), and the fixed texts of isqrt, factorial, comb, perm, floor/ceil/trunc, fma,
#   fsum, dist, nextafter, isclose and log's base 1
# exercises: 05-stdlib/modules.md's `math` row
#
# The expected strings are what CPython 3.14 prints; the harness oracle re-runs the file under CPython as well.
# Not here: `log`/`log2`/`log10` of an `int` <= 0, which CPython words "expected a positive input" (no value, the
# int may be any size) -- NatPy converts the int to `float` at the call, so its message carries the value
# (modules.md's `math` row).

from __future__ import annotations
import math
from typing import Callable
from test_registry import ITestRegistry


def _msg(f: Callable[[], float]) -> str:
    try:
        f()
    except ValueError as e:
        return "ValueError: " + str(e)
    except OverflowError as e:
        return "OverflowError: " + str(e)
    except ZeroDivisionError as e:
        return "ZeroDivisionError: " + str(e)
    return "ok"


def _int_msg(f: Callable[[], int]) -> str:
    try:
        f()
    except ValueError as e:
        return "ValueError: " + str(e)
    except OverflowError as e:
        return "OverflowError: " + str(e)
    return "ok"


INF: float = math.inf


def test_sqrt_and_logs() -> None:
    assert _msg(lambda: math.sqrt(-2.0)) == "ValueError: expected a nonnegative input, got -2.0"
    assert _msg(lambda: math.sqrt(-1)) == "ValueError: expected a nonnegative input, got -1.0"
    assert _msg(lambda: math.sqrt(-INF)) == "ValueError: expected a nonnegative input, got -inf"
    assert _msg(lambda: math.sqrt(-0.1)) == "ValueError: expected a nonnegative input, got -0.1"
    assert _msg(lambda: math.sqrt(-123.456)) == "ValueError: expected a nonnegative input, got -123.456"
    assert _msg(lambda: math.sqrt(-1e300)) == "ValueError: expected a nonnegative input, got -1e+300"
    assert _msg(lambda: math.sqrt(-1e-300)) == "ValueError: expected a nonnegative input, got -1e-300"
    assert _msg(lambda: math.sqrt(-5e-324)) == "ValueError: expected a nonnegative input, got -5e-324"
    assert _msg(lambda: math.sqrt(-1e16)) == "ValueError: expected a nonnegative input, got -1e+16"
    assert _msg(lambda: math.sqrt(-1234567890123456.0)) == "ValueError: expected a nonnegative input, got -1234567890123456.0"
    assert _msg(lambda: math.sqrt(-0.0001)) == "ValueError: expected a nonnegative input, got -0.0001"
    assert _msg(lambda: math.sqrt(-0.00001)) == "ValueError: expected a nonnegative input, got -1e-05"
    assert _msg(lambda: math.sqrt(-0.0)) == "ok"
    assert _msg(lambda: math.log(0.0)) == "ValueError: expected a positive input, got 0.0"
    assert _msg(lambda: math.log(-0.0)) == "ValueError: expected a positive input, got -0.0"
    assert _msg(lambda: math.log(-1.0)) == "ValueError: expected a positive input, got -1.0"
    assert _msg(lambda: math.log(-INF)) == "ValueError: expected a positive input, got -inf"
    assert _msg(lambda: math.log(1e-400)) == "ValueError: expected a positive input, got 0.0"
    assert _msg(lambda: math.log(-1e22)) == "ValueError: expected a positive input, got -1e+22"
    # With a base: the value is checked first, then the base, then log(base) == 0 divides.
    assert _msg(lambda: math.log(0.0, 2.0)) == "ValueError: expected a positive input, got 0.0"
    assert _msg(lambda: math.log(2.0, 0.0)) == "ValueError: expected a positive input, got 0.0"
    assert _msg(lambda: math.log(2.0, -2.5)) == "ValueError: expected a positive input, got -2.5"
    assert _msg(lambda: math.log(-1.0, -3.0)) == "ValueError: expected a positive input, got -1.0"
    assert _msg(lambda: math.log(-1.0, 1.0)) == "ValueError: expected a positive input, got -1.0"
    assert _msg(lambda: math.log(2.0, 1.0)) == "ZeroDivisionError: division by zero"
    assert _msg(lambda: math.log(1.0, 1.0)) == "ZeroDivisionError: division by zero"
    assert _msg(lambda: math.log2(0.0)) == "ValueError: expected a positive input, got 0.0"
    assert _msg(lambda: math.log2(-INF)) == "ValueError: expected a positive input, got -inf"
    assert _msg(lambda: math.log10(-2.5)) == "ValueError: expected a positive input, got -2.5"
    assert _msg(lambda: math.log10(-0.0)) == "ValueError: expected a positive input, got -0.0"
    assert _msg(lambda: math.log1p(-1.0)) == "ValueError: expected argument value > -1, got -1.0"
    assert _msg(lambda: math.log1p(-2)) == "ValueError: expected argument value > -1, got -2.0"
    assert _msg(lambda: math.log1p(-INF)) == "ValueError: expected argument value > -1, got -inf"
    # NaN is no domain error anywhere: it propagates.
    assert _msg(lambda: math.log(math.nan)) == "ok"
    assert _msg(lambda: math.sqrt(math.nan)) == "ok"


def test_trigonometric_and_hyperbolic() -> None:
    assert _msg(lambda: math.sin(INF)) == "ValueError: expected a finite input, got inf"
    assert _msg(lambda: math.cos(-INF)) == "ValueError: expected a finite input, got -inf"
    assert _msg(lambda: math.tan(INF)) == "ValueError: expected a finite input, got inf"
    assert _msg(lambda: math.asin(2.0)) == "ValueError: expected a number in range from -1 up to 1, got 2.0"
    assert _msg(lambda: math.asin(-1.5)) == "ValueError: expected a number in range from -1 up to 1, got -1.5"
    assert _msg(lambda: math.acos(INF)) == "ValueError: expected a number in range from -1 up to 1, got inf"
    assert _msg(lambda: math.acos(-2)) == "ValueError: expected a number in range from -1 up to 1, got -2.0"
    assert _msg(lambda: math.acos(1.0000000000000002)) == "ValueError: expected a number in range from -1 up to 1, got 1.0000000000000002"
    assert _msg(lambda: math.acosh(0.5)) == "ValueError: expected argument value not less than 1, got 0.5"
    assert _msg(lambda: math.acosh(-INF)) == "ValueError: expected argument value not less than 1, got -inf"
    assert _msg(lambda: math.acosh(0)) == "ValueError: expected argument value not less than 1, got 0.0"
    assert _msg(lambda: math.atanh(1.0)) == "ValueError: expected a number between -1 and 1, got 1.0"
    assert _msg(lambda: math.atanh(-1.0)) == "ValueError: expected a number between -1 and 1, got -1.0"
    assert _msg(lambda: math.atanh(2.0)) == "ValueError: expected a number between -1 and 1, got 2.0"
    assert _msg(lambda: math.sinh(1000.0)) == "OverflowError: math range error"
    assert _msg(lambda: math.cosh(-1000.0)) == "OverflowError: math range error"


def test_unchanged_texts() -> None:
    # The functions CPython 3.14 left on the generic texts.
    assert _msg(lambda: math.exp(1000.0)) == "OverflowError: math range error"
    assert _msg(lambda: math.exp2(1025.0)) == "OverflowError: math range error"
    assert _msg(lambda: math.expm1(1000.0)) == "OverflowError: math range error"
    assert _msg(lambda: math.pow(-1.0, 0.5)) == "ValueError: math domain error"
    assert _msg(lambda: math.pow(0.0, -1.0)) == "ValueError: math domain error"
    assert _msg(lambda: math.pow(-0.0, -3.0)) == "ValueError: math domain error"
    assert _msg(lambda: math.pow(10.0, 400.0)) == "OverflowError: math range error"
    assert _msg(lambda: math.pow(-10.0, 401.0)) == "OverflowError: math range error"
    assert _msg(lambda: math.fmod(INF, 1.0)) == "ValueError: math domain error"
    assert _msg(lambda: math.fmod(1.0, 0.0)) == "ValueError: math domain error"
    assert _msg(lambda: math.remainder(-INF, 1.0)) == "ValueError: math domain error"
    assert _msg(lambda: math.remainder(1.0, 0.0)) == "ValueError: math domain error"
    assert _msg(lambda: math.ldexp(1.0, 2000)) == "OverflowError: math range error"
    assert _msg(lambda: math.fma(INF, 0.0, 1.0)) == "ValueError: invalid operation in fma"
    assert _msg(lambda: math.fma(1e308, 10.0, 0.0)) == "OverflowError: overflow in fma"
    assert _msg(lambda: math.fsum([1e308, 1e308])) == "OverflowError: intermediate overflow in fsum"
    assert _msg(lambda: math.fsum([INF, -INF])) == "ValueError: -inf + inf in fsum"
    assert _msg(lambda: math.dist([1.0], [1.0, 2.0])) == "ValueError: both points must have the same number of dimensions"
    assert _msg(lambda: math.nextafter(1.0, 2.0, steps=-1)) == "ValueError: steps must be a non-negative integer"
    assert _int_msg(lambda: int(math.isclose(1.0, 1.0, rel_tol=-1.0))) == "ValueError: tolerances must be non-negative"
    assert _int_msg(lambda: int(math.isclose(1.0, 1.0, abs_tol=-1.0))) == "ValueError: tolerances must be non-negative"
    assert _int_msg(lambda: math.floor(math.nan)) == "ValueError: cannot convert float NaN to integer"
    assert _int_msg(lambda: math.ceil(-INF)) == "OverflowError: cannot convert float infinity to integer"
    assert _int_msg(lambda: math.trunc(INF)) == "OverflowError: cannot convert float infinity to integer"
    assert _int_msg(lambda: math.isqrt(-1)) == "ValueError: isqrt() argument must be nonnegative"
    assert _int_msg(lambda: math.factorial(-1)) == "ValueError: factorial() not defined for negative values"
    assert _int_msg(lambda: math.comb(-1, 2)) == "ValueError: n must be a non-negative integer"
    assert _int_msg(lambda: math.comb(5, -1)) == "ValueError: k must be a non-negative integer"
    assert _int_msg(lambda: math.perm(-1, 2)) == "ValueError: n must be a non-negative integer"
    assert _int_msg(lambda: math.perm(5, -1)) == "ValueError: k must be a non-negative integer"
    assert _int_msg(lambda: math.perm(-3)) == "ValueError: factorial() not defined for negative values"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sqrt_and_logs, test_sqrt_and_logs.__name__)
    registry.add_test_method(test_trigonometric_and_hyperbolic, test_trigonometric_and_hyperbolic.__name__)
    registry.add_test_method(test_unchanged_texts, test_unchanged_texts.__name__)
