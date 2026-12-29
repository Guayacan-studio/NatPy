"""math -- basic math functions and constants.

Leaf calls to <cmath> with CPython 3.14's errors around them: a NaN from
arguments that are not NaN is a ValueError with that function's own message
(`sqrt(-2.0)`: "expected a nonnegative input, got -2.0") or "math domain
error" where CPython has none, and an infinity from finite arguments is
OverflowError("math range error"), or the domain error at a pole. The
transcendental functions are the platform's, so they agree with CPython to the
last bit only where its libm does; `hypot`, `dist` (math_native.h) and `fsum`
are bit-identical to CPython's.

What differs from CPython:

* `log`, `log2` and `log10` of an int <= 0 name the value ("got 0.0"), since the
  int becomes a float at the call. An int overload would tell the two apart, but
  the function could then no longer be used as a value (`map(math.log2, xs)`).
* ints are 64-bit: `factorial` (above 20), `comb`, `perm`, `lcm` and `prod` raise
  OverflowError where CPython's result is larger.
* `prod`'s `start` may also be given by position.
* `gamma`, `lgamma` and `sumprod` are not provided; `round` is NatPy's own.

The thin wrappers are `@__inline__` with their checks behind `unlikely()`, so
`math.sqrt` in a loop is the bare instruction and one well-predicted compare.

A function's `cython.float` and `cython.double` overloads are the native
scalars' own: they compute as <cmath> does (IEEE-754), so `sqrt(-1.0)` is NaN,
`log(0.0)` is -inf and `exp(1000.0)` is inf, with no domain check and no raise,
and they are `noexcept` -- each one's body is its own (functions-and-calls.md
§11a). Only the `float` overload is CPython's, with its ValueError/OverflowError
(primitives.md §2.3).
"""
from __future__ import annotations

from typing import Final, Iterable, NoReturn, Sequence, overload

import cython
from natpy import __cpp_include__, __emit_cpp__, __inline__, __noexcept__, unlikely


# Not cpp_only: the `@__inline__` wrappers below are compiled from this module's header, and a cpp_only include
# would block their glue (cpp-glue.md). The header is small and header-only.
__cpp_include__("<natpy_rt/math_native.h>", cpp_only=False)


# --- Constants ---------------------------------------------------------

pi: float = 3.141592653589793
e: float = 2.718281828459045
tau: float = 6.283185307179586
inf: float = __emit_cpp__[float]("std::numeric_limits<double>::infinity()")
nan: float = __emit_cpp__[float]("std::numeric_limits<double>::quiet_NaN()")


# --- Domain-error messages -----------------------------------------------
# CPython 3.14's `math_1` (Modules/mathmodule.c) gives most one-argument functions a message of their own, with the
# argument in it: `sqrt(-2.0)` is `ValueError("expected a nonnegative input, got -2.0")`. The functions without one
# (`pow`, `fmod`, `remainder`, ...) keep "math domain error". A `float` overload's guard passes one of these kinds and
# its argument to `_domain_error`, out of line, so an inlined wrapper's cold path is one call.

_MATH_DOMAIN: Final[int] = 0              # "math domain error" (no message of its own)
_EXPECT_FINITE: Final[int] = 1            # sin, cos, tan
_EXPECT_UNIT_RANGE: Final[int] = 2        # asin, acos
_EXPECT_POSITIVE: Final[int] = 3          # log (and its base), log2, log10
_EXPECT_NONNEGATIVE: Final[int] = 4       # sqrt
_EXPECT_AT_LEAST_ONE: Final[int] = 5      # acosh
_EXPECT_OPEN_UNIT: Final[int] = 6         # atanh
_EXPECT_ABOVE_MINUS_ONE: Final[int] = 7   # log1p


def _domain_error(kind: int, x: float) -> NoReturn:
    """Raise CPython 3.14's `ValueError` for a *kind* of domain error at the argument *x*, spelled as `repr(x)`
    (CPython formats it with `PyOS_double_to_string(x, 'r', 0, Py_DTSF_ADD_DOT_0)`, which is `float.__repr__`).

    CPython's `log`/`log2`/`log10` leave the value out for an `int` argument ("expected a positive input"), since it
    may be any size; NatPy converts an `int` to `float` at the call, so the argument here is always a `float`."""
    if kind == _EXPECT_FINITE:
        raise ValueError("expected a finite input, got " + repr(x))
    if kind == _EXPECT_UNIT_RANGE:
        raise ValueError("expected a number in range from -1 up to 1, got " + repr(x))
    if kind == _EXPECT_POSITIVE:
        raise ValueError("expected a positive input, got " + repr(x))
    if kind == _EXPECT_NONNEGATIVE:
        raise ValueError("expected a nonnegative input, got " + repr(x))
    if kind == _EXPECT_AT_LEAST_ONE:
        raise ValueError("expected argument value not less than 1, got " + repr(x))
    if kind == _EXPECT_OPEN_UNIT:
        raise ValueError("expected a number between -1 and 1, got " + repr(x))
    if kind == _EXPECT_ABOVE_MINUS_ONE:
        raise ValueError("expected argument value > -1, got " + repr(x))
    raise ValueError("math domain error")


# --- Trigonometric functions -------------------------------------------

@overload
@__noexcept__
def sin(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::sin(x)")
@overload
@__noexcept__
def sin(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::sin(x)")
@overload
def sin(x: float) -> float: ...
@__inline__
def sin(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the sine of *x* (radians)."""
    return _check_result(__emit_cpp__[float]("std::sin(x)"), x, False, _EXPECT_FINITE)


@overload
@__noexcept__
def cos(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::cos(x)")
@overload
@__noexcept__
def cos(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::cos(x)")
@overload
def cos(x: float) -> float: ...
@__inline__
def cos(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the cosine of *x* (radians)."""
    return _check_result(__emit_cpp__[float]("std::cos(x)"), x, False, _EXPECT_FINITE)


@overload
@__noexcept__
def tan(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::tan(x)")
@overload
@__noexcept__
def tan(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::tan(x)")
@overload
def tan(x: float) -> float: ...
@__inline__
def tan(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the tangent of *x* (radians)."""
    return _check_result(__emit_cpp__[float]("std::tan(x)"), x, False, _EXPECT_FINITE)


# --- Inverse trigonometric functions -----------------------------------

@overload
@__noexcept__
def asin(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::asin(x)")
@overload
@__noexcept__
def asin(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::asin(x)")
@overload
def asin(x: float) -> float: ...
@__inline__
def asin(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the arcsine of *x*."""
    if unlikely(x < -1.0 or x > 1.0):
        _domain_error(_EXPECT_UNIT_RANGE, x)
    return __emit_cpp__[float]("std::asin(x)")


@overload
@__noexcept__
def acos(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::acos(x)")
@overload
@__noexcept__
def acos(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::acos(x)")
@overload
def acos(x: float) -> float: ...
@__inline__
def acos(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the arccosine of *x*."""
    if unlikely(x < -1.0 or x > 1.0):
        _domain_error(_EXPECT_UNIT_RANGE, x)
    return __emit_cpp__[float]("std::acos(x)")


@overload
def atan(x: cython.float) -> cython.float: ...
@overload
def atan(x: cython.double) -> cython.double: ...
@overload
def atan(x: float) -> float: ...
@__inline__
@__noexcept__
def atan(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the arctangent of *x*."""
    return __emit_cpp__[float]("std::atan(x)")


@overload
def atan2(y: cython.float, x: cython.float) -> cython.float: ...
@overload
def atan2(y: cython.double, x: cython.double) -> cython.double: ...
@overload
def atan2(y: float, x: float) -> float: ...
@__inline__
@__noexcept__
def atan2(y: cython.float | cython.double | float, x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return atan(y / x), using the signs of both arguments to pick the
    correct quadrant."""
    return __emit_cpp__[float]("std::atan2(y, x)")


# --- Angular conversion --------------------------------------------------

@overload
def radians(x: cython.float) -> cython.float: ...
@overload
def radians(x: cython.double) -> cython.double: ...
@overload
def radians(x: float) -> float: ...
@__inline__
def radians(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Convert *x* from degrees to radians."""
    return x * pi / 180.0


@overload
def degrees(x: cython.float) -> cython.float: ...
@overload
def degrees(x: cython.double) -> cython.double: ...
@overload
def degrees(x: float) -> float: ...
@__inline__
def degrees(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Convert *x* from radians to degrees."""
    return x * 180.0 / pi


# --- Logarithmic functions ---------------------------------------------

@overload
@__noexcept__
def log(x: cython.float, base: float | None = ...) -> cython.float:
    if base is None:
        return __emit_cpp__[cython.float]("std::log(x)")
    b: float = base
    return __emit_cpp__[cython.float]("static_cast<float>(std::log(x) / std::log(b))")
@overload
@__noexcept__
def log(x: cython.double, base: float | None = ...) -> cython.double:
    if base is None:
        return __emit_cpp__[cython.double]("std::log(x)")
    b: float = base
    return __emit_cpp__[cython.double]("std::log(x) / std::log(b)")
@overload
def log(x: float, base: float | None = ...) -> float: ...
@__inline__
def log(x: cython.float | cython.double | float, base: float | None = None) -> cython.float | cython.double | float:
    """Return the logarithm of *x*.

    If *base* is given, return log_base(x); otherwise use natural log.
    """
    if unlikely(x <= 0):
        _domain_error(_EXPECT_POSITIVE, x)
    if base is None:
        return __emit_cpp__[float]("std::log(x)")
    else:
        b: float = base
        if unlikely(b <= 0):
            _domain_error(_EXPECT_POSITIVE, b)
        # log(1) is 0: CPython divides by it and raises ZeroDivisionError.
        if unlikely(b == 1):
            raise ZeroDivisionError("division by zero")
        return __emit_cpp__[float]("std::log(x) / std::log(b)")


@overload
@__noexcept__
def log2(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::log2(x)")
@overload
@__noexcept__
def log2(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::log2(x)")
@overload
def log2(x: float) -> float: ...
@__inline__
def log2(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the base-2 logarithm of *x*."""
    if unlikely(x <= 0):
        _domain_error(_EXPECT_POSITIVE, x)
    return __emit_cpp__[float]("std::log2(x)")


@overload
@__noexcept__
def log10(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::log10(x)")
@overload
@__noexcept__
def log10(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::log10(x)")
@overload
def log10(x: float) -> float: ...
@__inline__
def log10(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the base-10 logarithm of *x*."""
    if unlikely(x <= 0):
        _domain_error(_EXPECT_POSITIVE, x)
    return __emit_cpp__[float]("std::log10(x)")


# --- Exponential functions ---------------------------------------------

@overload
@__noexcept__
def exp(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::exp(x)")
@overload
@__noexcept__
def exp(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::exp(x)")
@overload
def exp(x: float) -> float: ...
@__inline__
def exp(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return e raised to the power *x*."""
    return _check_result(__emit_cpp__[float]("std::exp(x)"), x, True, _MATH_DOMAIN)


@overload
@__noexcept__
def exp2(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::exp2(x)")
@overload
@__noexcept__
def exp2(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::exp2(x)")
@overload
def exp2(x: float) -> float: ...
@__inline__
def exp2(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return 2 raised to the power *x*."""
    return _check_result(__emit_cpp__[float]("std::exp2(x)"), x, True, _MATH_DOMAIN)


# --- Power functions ---------------------------------------------------

@overload
@__noexcept__
def sqrt(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::sqrt(x)")
@overload
@__noexcept__
def sqrt(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::sqrt(x)")
@overload
def sqrt(x: float) -> float: ...
@__inline__
def sqrt(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the square root of *x*."""
    if unlikely(x < 0):
        _domain_error(_EXPECT_NONNEGATIVE, x)
    return __emit_cpp__[float]("std::sqrt(x)")


@overload
def cbrt(x: cython.float) -> cython.float: ...
@overload
def cbrt(x: cython.double) -> cython.double: ...
@overload
def cbrt(x: float) -> float: ...
@__inline__
@__noexcept__
def cbrt(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the cube root of *x*."""
    return __emit_cpp__[float]("std::cbrt(x)")


@overload
@__noexcept__
def pow(base: cython.float, exp: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::pow(base, exp)")
@overload
@__noexcept__
def pow(base: cython.double, exp: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::pow(base, exp)")
@overload
def pow(base: float, exp: float) -> float: ...
@__inline__
def pow(base: cython.float | cython.double | float, exp: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return base raised to the power *exp*."""
    result: float = __emit_cpp__[float]("std::pow(base, exp)")
    if unlikely(isnan(result) and not (isnan(base) or isnan(exp))):
        raise ValueError("math domain error")
    if unlikely(isinf(result) and isfinite(base) and isfinite(exp)):
        if base == 0.0:
            raise ValueError("math domain error")
        raise OverflowError("math range error")
    return result


def isqrt(n: int) -> int:
    """Return the floor of the exact square root of non-negative integer *n*.

    Computed via a double-precision estimate followed by an integer
    correction step (rather than pure `std::sqrt` truncation), since a
    float64 mantissa cannot represent every int64_t exactly near the top
    of the domain -- the correction keeps the result exact across the
    full int64_t range.
    """
    if unlikely(n < 0):
        raise ValueError("isqrt() argument must be nonnegative")
    __emit_cpp__("""
    uint64_t un = static_cast<uint64_t>(n);
    if (un == 0) {
        return static_cast<int64_t>(0);
    }
    uint64_t x = static_cast<uint64_t>(std::sqrt(static_cast<double>(un)));
    // The estimate is never low: the square of the root rounds to a double whose square root rounds to the root itself.
    while (x > un / x) {
        x--;
    }
    return static_cast<int64_t>(x);
    """)


# --- Rounding functions ------------------------------------------------

@__inline__
def floor(x: float) -> int:
    """Return the largest integer <= x."""
    return _to_int(__emit_cpp__[float]("std::floor(x)"))


@__inline__
def ceil(x: float) -> int:
    """Return the smallest integer >= x."""
    return _to_int(__emit_cpp__[float]("std::ceil(x)"))


def round(x: float, ndigits: int | None = None) -> float:
    """Round to *ndigits* decimal places (default: 0)."""
    if ndigits is None:
        return __emit_cpp__[float]("std::round(x)")
    factor: float = 10.0 ** ndigits
    return round(x * factor) / factor


# --- Comparison and classification -------------------------------------

@__inline__
@__noexcept__
def isfinite(x: float) -> bool:
    """Return True if *x* is finite."""
    return __emit_cpp__[bool]("std::isfinite(x)")


@__inline__
@__noexcept__
def isinf(x: float) -> bool:
    """Return True if *x* is infinite."""
    return __emit_cpp__[bool]("std::isinf(x)")


@__inline__
@__noexcept__
def isnan(x: float) -> bool:
    """Return True if *x* is NaN."""
    return __emit_cpp__[bool]("std::isnan(x)")


def isclose(a: float, b: float, *, rel_tol: float = 1e-09, abs_tol: float = 0.0) -> bool:
    """Return True if *a* and *b* are approximately equal.

    Matches CPython's ``math.isclose`` exactly, including its real
    signature: ``rel_tol``/``abs_tol`` are genuine keyword-only parameters
    (the `*` marker, functions-and-calls.md's keyword-only-parameter
    section) -- lowered to a synthesized presence-bitmask struct bundled
    as this function's trailing C++ argument, not ordinary positional-or-
    keyword parameters with C++ default arguments as in earlier NatPy
    versions (see docs/04-compiler-internals/known-gaps.md's former gap #2,
    now removed).

    Two equal infinities of the same sign compare close (short-circuited by
    the ``a == b`` check below, before the ``isinf`` rejection); NaN is
    never close to anything, including itself.
    """
    if rel_tol < 0.0 or abs_tol < 0.0:
        raise ValueError("tolerances must be non-negative")
    __emit_cpp__("""
    if (a == b) {
        return true;
    }
    if (std::isinf(a) || std::isinf(b)) {
        return false;
    }
    double diff = std::fabs(b - a);
    double a_abs = std::fabs(a);
    double b_abs = std::fabs(b);
    double bound = rel_tol * (a_abs > b_abs ? a_abs : b_abs);
    if (abs_tol > bound) {
        bound = abs_tol;
    }
    return diff <= bound;
    """)


# --- Functions added after the first carve-out ----------------------------
# CPython's `math` surface, ported with its error rules: a NaN result from a
# non-NaN argument is a `ValueError` (the function's own message, see
# `_domain_error`), an infinite result from a finite argument is
# `OverflowError("math range error")` (or the domain error for the functions
# CPython treats as poles), integer results that do not fit NatPy's 64-bit
# `int` are `OverflowError`.


@__inline__
def _check_result(result: float, arg: float, can_overflow: bool, kind: int) -> float:
    """CPython's `math_1` error mapping for a one-argument libm call; *kind* is the domain error's message
    (`_domain_error`)."""
    if unlikely(isnan(result) and not isnan(arg)):
        _domain_error(kind, arg)
    if unlikely(isinf(result) and isfinite(arg)):
        if can_overflow:
            raise OverflowError("math range error")
        _domain_error(kind, arg)
    return result


@overload
def fabs(x: cython.float) -> cython.float: ...
@overload
def fabs(x: cython.double) -> cython.double: ...
@overload
def fabs(x: float) -> float: ...
@__inline__
@__noexcept__
def fabs(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the absolute value of *x*."""
    return __emit_cpp__[float]("std::fabs(x)")


@__inline__
def trunc(x: float) -> int:
    """Return *x* truncated toward zero (`OverflowError` / `ValueError` for infinity / NaN, or past 64 bits)."""
    return _to_int(__emit_cpp__[float]("std::trunc(x)"))


@__inline__
def _to_int(x: float) -> int:
    if unlikely(isnan(x)):
        raise ValueError("cannot convert float NaN to integer")
    if unlikely(isinf(x)):
        raise OverflowError("cannot convert float infinity to integer")
    if unlikely(x >= 9223372036854775808.0 or x < -9223372036854775808.0):
        raise OverflowError("float too large to fit in a 64-bit int")
    return __emit_cpp__[int]("static_cast<int64_t>(x)")


@overload
def copysign(x: cython.float, y: cython.float) -> cython.float: ...
@overload
def copysign(x: cython.double, y: cython.double) -> cython.double: ...
@overload
def copysign(x: float, y: float) -> float: ...
@__inline__
@__noexcept__
def copysign(x: cython.float | cython.double | float, y: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return *x* with the sign of *y*."""
    return __emit_cpp__[float]("std::copysign(x, y)")


@overload
@__noexcept__
def fmod(x: cython.float, y: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::fmod(x, y)")
@overload
@__noexcept__
def fmod(x: cython.double, y: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::fmod(x, y)")
@overload
def fmod(x: float, y: float) -> float: ...
@__inline__
def fmod(x: cython.float | cython.double | float, y: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the C-library remainder `fmod(x, y)` (sign of *x*)."""
    if unlikely(isinf(x) and not isnan(y)):
        raise ValueError("math domain error")
    if unlikely(y == 0.0 and not isnan(x)):
        raise ValueError("math domain error")
    return __emit_cpp__[float]("std::fmod(x, y)")


@__inline__
def remainder(x: float, y: float) -> float:
    """Return the IEEE 754 remainder of *x* with respect to *y*."""
    if unlikely(isinf(x) and not isnan(y)):
        raise ValueError("math domain error")
    if unlikely(y == 0.0 and not isnan(x)):
        raise ValueError("math domain error")
    return __emit_cpp__[float]("std::remainder(x, y)")


@__noexcept__
def modf(x: float) -> tuple[float, float]:
    """Return `(fractional part, integer part)` of *x*, both with the sign of *x*."""
    whole: float = 0.0
    frac: float = 0.0
    __emit_cpp__("""
    double __ip = 0.0;
    frac = std::modf(x, &__ip);
    whole = __ip;
    """)
    return (frac, whole)


@__noexcept__
def frexp(x: float) -> tuple[float, int]:
    """Return `(m, e)` with `x == m * 2**e` and `0.5 <= abs(m) < 1` (or `m == x`, `e == 0` for 0, inf, NaN)."""
    if x == 0.0 or isinf(x) or isnan(x):
        return (x, 0)
    exponent: int = 0
    mantissa: float = 0.0
    __emit_cpp__("""
    int __e = 0;
    mantissa = std::frexp(x, &__e);
    exponent = __e;
    """)
    return (mantissa, exponent)


def ldexp(x: float, i: int) -> float:
    """Return `x * 2**i`."""
    if x == 0.0 or isinf(x) or isnan(x):
        return x
    result: float = __emit_cpp__[float]("std::ldexp(x, static_cast<int>(std::clamp<int64_t>(i, -100000, 100000)))")
    if unlikely(isinf(result)):
        raise OverflowError("math range error")
    return result


@overload
@__noexcept__
def sinh(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::sinh(x)")
@overload
@__noexcept__
def sinh(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::sinh(x)")
@overload
def sinh(x: float) -> float: ...
@__inline__
def sinh(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the hyperbolic sine of *x*."""
    return _check_result(__emit_cpp__[float]("std::sinh(x)"), x, True, _MATH_DOMAIN)


@overload
@__noexcept__
def cosh(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::cosh(x)")
@overload
@__noexcept__
def cosh(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::cosh(x)")
@overload
def cosh(x: float) -> float: ...
@__inline__
def cosh(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the hyperbolic cosine of *x*."""
    return _check_result(__emit_cpp__[float]("std::cosh(x)"), x, True, _MATH_DOMAIN)


@overload
def tanh(x: cython.float) -> cython.float: ...
@overload
def tanh(x: cython.double) -> cython.double: ...
@overload
def tanh(x: float) -> float: ...
@__inline__
@__noexcept__
def tanh(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the hyperbolic tangent of *x*."""
    return __emit_cpp__[float]("std::tanh(x)")


@overload
def asinh(x: cython.float) -> cython.float: ...
@overload
def asinh(x: cython.double) -> cython.double: ...
@overload
def asinh(x: float) -> float: ...
@__inline__
@__noexcept__
def asinh(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the inverse hyperbolic sine of *x*."""
    return __emit_cpp__[float]("std::asinh(x)")


@overload
@__noexcept__
def acosh(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::acosh(x)")
@overload
@__noexcept__
def acosh(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::acosh(x)")
@overload
def acosh(x: float) -> float: ...
@__inline__
def acosh(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the inverse hyperbolic cosine of *x*."""
    return _check_result(__emit_cpp__[float]("std::acosh(x)"), x, False, _EXPECT_AT_LEAST_ONE)


@overload
@__noexcept__
def atanh(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::atanh(x)")
@overload
@__noexcept__
def atanh(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::atanh(x)")
@overload
def atanh(x: float) -> float: ...
@__inline__
def atanh(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return the inverse hyperbolic tangent of *x*."""
    return _check_result(__emit_cpp__[float]("std::atanh(x)"), x, False, _EXPECT_OPEN_UNIT)


@overload
@__noexcept__
def log1p(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::log1p(x)")
@overload
@__noexcept__
def log1p(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::log1p(x)")
@overload
def log1p(x: float) -> float: ...
@__inline__
def log1p(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return `log(1 + x)`, accurate for small *x*."""
    return _check_result(__emit_cpp__[float]("std::log1p(x)"), x, False, _EXPECT_ABOVE_MINUS_ONE)


@overload
@__noexcept__
def expm1(x: cython.float) -> cython.float:
    return __emit_cpp__[cython.float]("std::expm1(x)")
@overload
@__noexcept__
def expm1(x: cython.double) -> cython.double:
    return __emit_cpp__[cython.double]("std::expm1(x)")
@overload
def expm1(x: float) -> float: ...
@__inline__
def expm1(x: cython.float | cython.double | float) -> cython.float | cython.double | float:
    """Return `exp(x) - 1`, accurate for small *x*."""
    return _check_result(__emit_cpp__[float]("std::expm1(x)"), x, True, _MATH_DOMAIN)


@__inline__
@__noexcept__
def erf(x: float) -> float:
    """Return the error function of *x*."""
    return __emit_cpp__[float]("std::erf(x)")


@__inline__
@__noexcept__
def erfc(x: float) -> float:
    """Return the complementary error function of *x*."""
    return __emit_cpp__[float]("std::erfc(x)")


def nextafter(x: float, y: float, steps: int | None = None) -> float:
    """Return the next float after *x* toward *y* (`steps` times)."""
    count: int = 1
    if steps is not None:
        if steps < 0:
            raise ValueError("steps must be a non-negative integer")
        count = steps
    result: float = x
    i: int = 0
    while i < count:
        result = __emit_cpp__[float]("std::nextafter(result, y)")
        i += 1
    return result


@__noexcept__
def ulp(x: float) -> float:
    """Return the value of the least significant bit of *x*."""
    if isnan(x):
        return x
    ax: float = fabs(x)
    if isinf(ax):
        return ax
    upper: float = __emit_cpp__[float]("std::nextafter(ax, std::numeric_limits<double>::infinity())")
    if isinf(upper):
        lower: float = __emit_cpp__[float]("std::nextafter(ax, 0.0)")
        return ax - lower
    return upper - ax


@__inline__
def fma(x: float, y: float, z: float) -> float:
    """Return `x * y + z` computed with a single rounding."""
    result: float = __emit_cpp__[float]("std::fma(x, y, z)")
    if unlikely(isnan(result) and not (isnan(x) or isnan(y) or isnan(z))):
        raise ValueError("invalid operation in fma")
    if unlikely(isinf(result) and isfinite(x) and isfinite(y) and isfinite(z)):
        raise OverflowError("overflow in fma")
    return result


# --- hypot / dist: CPython's `vector_norm` ----------------------------------


def _vector_norm(values: list[float]) -> float:
    """The Euclidean norm of *values* with CPython's `vector_norm`: scale by a power of two, sum
    the squares in double-double (Dekker / Neumaier), take the square root and apply one
    differential correction, so the result is within one ulp and usually correctly rounded."""
    n: int = len(values)
    biggest: float = 0.0
    found_nan: bool = False
    for v in values:
        a: float = fabs(v)
        if isnan(a):
            found_nan = True
        elif a > biggest:
            biggest = a
    if isinf(biggest):
        return biggest
    if found_nan:
        return nan
    if biggest == 0.0 or n <= 1:
        return biggest
    return __emit_cpp__[float]("""
    [&]() -> double {
        std::vector<double> __v;
        __v.reserve(static_cast<size_t>(values->len()));
        for (int64_t __i = 0; __i < static_cast<int64_t>(values->len()); ++__i) __v.push_back(values->getitem(__i));
        return NatPy::rt::natpy_rt_vector_norm(__v, biggest);
    }()
    """)


def hypot(*coordinates: float) -> float:
    """Return the Euclidean norm `sqrt(sum(x**2 for x in coordinates))`, for any number of coordinates."""
    return _vector_norm(list(coordinates))


def dist(p: Sequence[float], q: Sequence[float]) -> float:
    """Return the Euclidean distance between points *p* and *q* (equal dimension)."""
    if len(p) != len(q):
        raise ValueError("both points must have the same number of dimensions")
    diffs: list[float] = []
    for i in range(len(p)):
        diffs.append(p[i] - q[i])
    return _vector_norm(diffs)


# --- Sums and products ------------------------------------------------------


def fsum(seq: Iterable[float] | Iterable[int]) -> float:
    """Return an accurate floating-point sum of *seq*: Shewchuk's algorithm exactly as CPython's `fsum` (the
    result is correctly rounded barring intermediate overflow)."""
    partials: list[float] = []
    special_sum: float = 0.0
    inf_sum: float = 0.0
    for item in seq:
        x: float = float(item)
        xsave: float = x
        i: int = 0
        j: int = 0
        n: int = len(partials)
        while j < n:
            y: float = partials[j]
            if fabs(x) < fabs(y):
                t: float = x
                x = y
                y = t
            hi: float = x + y
            yr: float = hi - x
            lo: float = y - yr
            if lo != 0.0:
                partials[i] = lo
                i += 1
            x = hi
            j += 1
        del partials[i:]
        if x != 0.0:
            if not isfinite(x):
                if isfinite(xsave):
                    raise OverflowError("intermediate overflow in fsum")
                if isinf(xsave):
                    inf_sum += xsave
                special_sum += xsave
                partials.clear()
            else:
                partials.append(x)
    if special_sum != 0.0:
        if isnan(inf_sum):
            raise ValueError("-inf + inf in fsum")
        return special_sum
    count: int = len(partials)
    total: float = 0.0
    if count > 0:
        count -= 1
        total = partials[count]
        lo2: float = 0.0
        while count > 0:
            x2: float = total
            count -= 1
            y2: float = partials[count]
            total = x2 + y2
            yr2: float = total - x2
            lo2 = y2 - yr2
            if lo2 != 0.0:
                break
        if count > 0 and ((lo2 < 0.0 and partials[count - 1] < 0.0) or (lo2 > 0.0 and partials[count - 1] > 0.0)):
            y3: float = lo2 * 2.0
            x3: float = total + y3
            yr3: float = x3 - total
            if y3 == yr3:
                total = x3
    return total


# --- Integer functions ---------------------------------------------------------
# NatPy's `int` is a signed 64-bit integer, so a result that does not fit raises `OverflowError`
# where CPython would return a big integer.

_INT_MAX: Final[int] = 9223372036854775807
_INT_MIN: Final[int] = -9223372036854775807 - 1


def _mul_checked(a: int, b: int) -> int:
    """`a * b`, `OverflowError` when it does not fit in 64 bits."""
    fits: bool = __emit_cpp__[bool]("""[&]() -> bool {
        const uint64_t ua = a < 0 ? uint64_t{0} - static_cast<uint64_t>(a) : static_cast<uint64_t>(a);
        const uint64_t ub = b < 0 ? uint64_t{0} - static_cast<uint64_t>(b) : static_cast<uint64_t>(b);
        const uint64_t limit = static_cast<uint64_t>(INT64_MAX) + ((a < 0) != (b < 0) ? 1 : 0);
        return ub == 0 || ua <= limit / ub;
    }()""")
    if not fits:
        raise OverflowError("integer result does not fit in a 64-bit int")
    return a * b


def gcd(*integers: int) -> int:
    """The greatest common divisor of the arguments (`0` for none)."""
    result: int = 0
    for n in integers:
        a: int = _abs_int(result)
        b: int = _abs_int(n)
        while b != 0:
            t: int = a % b
            a = b
            b = t
        result = a
    return result


def _abs_int(n: int) -> int:
    """`abs(n)` (`OverflowError` for the minimum 64-bit integer)."""
    if n == _INT_MIN:
        raise OverflowError("integer result does not fit in a 64-bit int")
    return n if n >= 0 else -n


def lcm(*integers: int) -> int:
    """The least common multiple of the arguments (`1` for none, `0` if any is `0`)."""
    result: int = 1
    for n in integers:
        if n == 0:
            return 0
        g: int = gcd(result, n)
        result = _mul_checked(result // g, _abs_int(n))
    return result


def factorial(n: int) -> int:
    """`n!` (`ValueError` for negative *n*, `OverflowError` above 20)."""
    if n < 0:
        raise ValueError("factorial() not defined for negative values")
    result: int = 1
    i: int = 2
    while i <= n:
        result = _mul_checked(result, i)
        i += 1
    return result


def comb(n: int, k: int) -> int:
    """The number of ways to choose *k* of *n* items without order."""
    if n < 0:
        raise ValueError("n must be a non-negative integer")
    if k < 0:
        raise ValueError("k must be a non-negative integer")
    if k > n:
        return 0
    kk: int = k if k <= n - k else n - k
    result: int = 1
    i: int = 1
    while i <= kk:
        # result = result * (n - kk + i) / i, exact at every step; divide out the gcd first to avoid an
        # intermediate product that does not fit
        factor: int = n - kk + i
        g: int = gcd(result, i)
        result = _mul_checked(result // g, factor // (i // g))
        i += 1
    return result


def perm(n: int, k: int | None = None) -> int:
    """The number of ways to choose *k* of *n* items in order (`n!` when *k* is omitted)."""
    if k is None:
        return factorial(n)
    if n < 0:
        raise ValueError("n must be a non-negative integer")
    if k < 0:
        raise ValueError("k must be a non-negative integer")
    if k > n:
        return 0
    result: int = 1
    i: int = 0
    while i < k:
        result = _mul_checked(result, n - i)
        i += 1
    return result


@overload
def prod(iterable: Iterable[int], start: int = ...) -> int: ...
@overload
def prod(iterable: Iterable[float], start: float = ...) -> float: ...
def prod(iterable: Iterable[int] | Iterable[float], start: int | float = 1) -> int | float:
    """The product of the items of *iterable* times *start* -- an `int` for ints (`OverflowError` past 64 bits),
    a `float` for floats."""
    if isinstance(start, int):
        total: int = start
        for n in iterable:
            total = _mul_checked(total, n)
        return total
    ftotal: float = start
    for x in iterable:
        ftotal = ftotal * x
    return ftotal
