# natpy-test: kind=case expect=run
# summary: math against the CPython oracle: tau/inf/nan, hypot and dist (bit-identical to CPython's vector_norm),
#          fsum (Shewchuk, including the special-value and overflow errors), prod/gcd/lcm/factorial/comb/perm
#          (OverflowError where CPython's result would not fit 64 bits), modf/frexp/ldexp/copysign/fmod/remainder/
#          trunc/floor/ceil/ulp/nextafter/fma, and the hyperbolic/exponential/error functions with CPython's domain
#          and range errors
# exercises: runtime/python/natpy_stdlib/math.py, runtime/include/natpy_rt/math_native.h
#
# The literals are what a live CPython computes. Functions built from the C library's transcendental routines are
# compared to 1e-12 relative (libm vendors differ in the last ulp); the algorithmic ones are compared exactly.
# The harness oracle re-runs the file under CPython as well.

from __future__ import annotations
import math
from typing import Callable
from test_registry import ITestRegistry


def _outcome(f: Callable[[], float]) -> int:
    try:
        f()
    except ValueError:
        return 1
    except OverflowError:
        return 2
    return 0


def _int_outcome(f: Callable[[], int]) -> int:
    try:
        f()
    except ValueError:
        return 1
    except OverflowError:
        return 2
    return 0


def _close(a: float, b: float) -> bool:
    if a == b:
        return True
    return abs(a - b) <= 1e-12 * max(abs(a), abs(b))


def test_constants() -> None:
    assert math.tau == 6.283185307179586
    assert math.tau == 2.0 * math.pi
    assert math.inf > 1e308 and math.isinf(math.inf)
    assert math.isnan(math.nan) and math.nan != math.nan


def test_hypot_and_dist_are_bit_identical() -> None:
    assert _same(math.hypot(3.0, 4.0), 5.0)
    assert _same(math.hypot(1.0, 2.0, 3.0), 3.7416573867739413)
    assert _same(math.hypot(), 0.0)
    assert _same(math.hypot(5.0), 5.0)
    assert _same(math.hypot(-7.5), 7.5)
    assert _same(math.hypot(1e+308, 1e+308), 1.4142135623730951e+308)
    assert _same(math.hypot(math.ldexp(0.98828125, -1063), math.ldexp(0.98828125, -1063)), math.ldexp(0.69873046875, -1062))
    assert _same(math.hypot(math.ldexp(0.5, -1073), math.ldexp(0.5, -1073), math.ldexp(0.5, -1073)), math.ldexp(0.5, -1072))
    assert _same(math.hypot(0.1, 0.2, 0.3), 0.3741657386773941)
    assert _same(math.hypot(1.0, 1e-17), 1.0)
    assert _same(math.hypot(123456789.123, 987654321.987, 0.001, 42.0), 995340463.6204455)
    assert _same(math.hypot(3.0, 4.0, 12.0), 13.0)
    assert _same(math.hypot(1e+200, 1e+200, 1e+200, 1e+200), 2e+200)
    assert _same(math.hypot(1.5, 2.5, 3.5, 4.5, 5.5, 6.5, 7.5), 13.028814220795383)
    assert _same(math.hypot(0.0, 0.0), 0.0)
    assert _same(math.hypot(-3.0, -4.0), 5.0)
    assert _same(math.hypot(2.2250738585072014e-308, 2.2250738585072014e-308), 3.1467296279827175e-308)
    assert _same(math.hypot(1e-05, 3e-05, 7e-05, 9e-05, 0.0001, 0.00022), 0.00026907248094147423)
    assert _same(math.hypot(math.inf, 1.0), math.inf)
    assert _same(math.hypot(1.0, -math.inf), math.inf)
    assert _same(math.hypot(math.nan, 1.0), math.nan)
    assert _same(math.hypot(math.nan, math.inf), math.inf)
    assert _same(math.dist([1.0, 2.0], [4.0, 6.0]), 5.0)
    assert _same(math.dist([0.0], [0.0]), 0.0)
    assert _same(math.dist([1.5, 2.5, 3.5], [0.5, 0.25, 9.0]), 6.025985396596975)
    assert _same(math.dist([], []), 0.0)
    assert _same(math.dist([1e+200, 1e+200], [-1e+200, -1e+200]), 2.82842712474619e+200)
    assert _same(math.dist([0.1, 0.2, 0.3, 0.4], [0.4, 0.3, 0.2, 0.1]), 0.447213595499958)
    assert _int_outcome_len() == 1


def _same(a: float, b: float) -> bool:
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return a == b and math.copysign(1.0, a) == math.copysign(1.0, b)


def _int_outcome_len() -> int:
    try:
        math.dist([1.0, 2.0], [1.0])
    except ValueError:
        return 1
    return 0


def test_fsum() -> None:
    assert _same(math.fsum([0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]), 1.0)
    assert _same(math.fsum([1e+100, 1.0, -1e+100, 1.0]), 2.0)
    assert _same(math.fsum([1e+16, 1.0, -1e+16]), 1.0)
    assert _same(math.fsum([]), 0.0)
    assert _same(math.fsum([1, 2, 3]), 6.0)
    assert _same(math.fsum([0.1, 0.2, 0.3]), 0.6)
    assert _same(math.fsum([1e-16, 1.0, 1e+16]), 1.0000000000000002e+16)
    assert _same(math.fsum([1.0, 1e-16, 1e-16]), 1.0000000000000002)
    assert _same(math.fsum([math.inf, 1.0]), math.inf)
    assert _same(math.fsum([-math.inf, 1.0]), -math.inf)
    assert _same(math.fsum([1.7976931348623157e+308, -1.7976931348623157e+308, 1.0]), 1.0)
    xs11: list[float] = [0.1] * 1000
    assert _same(math.fsum(xs11), 100.0)
    assert _same(math.fsum([9007199254740992.0, 1.0, 1.0]), 9007199254740994.0)
    assert _same(math.fsum([1.0, 1.1102230246251565e-16, 1.1102230246251565e-16]), 1.0000000000000002)
    assert _same(math.fsum([-0.0]), 0.0)
    assert _same(math.fsum([0.0, -0.0]), 0.0)
    assert _same(math.fsum([math.ldexp(0.5, -1073), math.ldexp(0.5, -1073), math.ldexp(0.5, -1073)]), math.ldexp(0.75, -1072))
    assert _same(math.fsum([1.0000000000000002, 1.1102230246251565e-16, 2.465190328815662e-32]), 1.0000000000000004)
    assert _outcome(lambda: math.fsum([math.inf, -math.inf])) == 1
    assert _outcome(lambda: math.fsum([1e308, 1e308])) == 2
    assert math.isnan(math.fsum([math.nan, 1.0]))


def test_prod_gcd_lcm() -> None:
    assert math.prod([1, 2, 3, 4]) == 24
    assert math.prod([2, 3], start=10) == 60
    assert math.prod([1.5, 2.0]) == 3.0
    assert math.prod([0.5, 4.0], start=3.0) == 6.0
    assert math.prod([2, 3]) == 6
    xs: list[int] = []
    assert math.prod(xs) == 1
    assert math.gcd(12, 18) == 6
    assert math.gcd(12, 18, 24) == 6
    assert math.gcd(0, 0) == 0
    assert math.gcd(0, 5) == 5
    assert math.gcd(-12, 18) == 6
    assert math.gcd(7) == 7
    assert math.gcd() == 0
    assert math.gcd(17, 5) == 1
    assert math.gcd(1099511627776, 1048576) == 1048576
    assert math.lcm(4, 6) == 12
    assert math.lcm(4, 6, 10) == 60
    assert math.lcm(0, 5) == 0
    assert math.lcm(-4, 6) == 12
    assert math.lcm(7) == 7
    assert math.lcm() == 1
    assert math.lcm(21, 6) == 42
    assert math.lcm(1048576, 3) == 3145728


def test_factorial_comb_perm() -> None:
    assert math.factorial(0) == 1
    assert math.factorial(1) == 1
    assert math.factorial(2) == 2
    assert math.factorial(3) == 6
    assert math.factorial(4) == 24
    assert math.factorial(5) == 120
    assert math.factorial(6) == 720
    assert math.factorial(7) == 5040
    assert math.factorial(8) == 40320
    assert math.factorial(9) == 362880
    assert math.factorial(10) == 3628800
    assert math.factorial(11) == 39916800
    assert math.factorial(12) == 479001600
    assert math.factorial(13) == 6227020800
    assert math.factorial(14) == 87178291200
    assert math.factorial(15) == 1307674368000
    assert math.factorial(16) == 20922789888000
    assert math.factorial(17) == 355687428096000
    assert math.factorial(18) == 6402373705728000
    assert math.factorial(19) == 121645100408832000
    assert math.factorial(20) == 2432902008176640000
    assert _int_outcome(lambda: math.factorial(-1)) == 1
    assert math.comb(0, 0) == 1
    assert math.comb(5, 0) == 1
    assert math.comb(5, 5) == 1
    assert math.comb(5, 6) == 0
    assert math.comb(10, 3) == 120
    assert math.comb(52, 5) == 2598960
    assert math.comb(60, 30) == 118264581564861424
    assert math.comb(62, 31) == 465428353255261088
    assert math.comb(30, 15) == 155117520
    assert math.comb(100, 2) == 4950
    assert math.comb(100, 98) == 4950
    assert math.comb(66, 33) == 7219428434016265740
    assert math.perm(5, 2) == 20
    assert math.perm(10, 3) == 720
    assert math.perm(5, 0) == 1
    assert math.perm(5, 5) == 120
    assert math.perm(5, 6) == 0
    assert math.perm(20, 20) == 2432902008176640000
    assert math.perm(25, 14) == 388588515194880000
    assert math.perm(5) == 120
    assert _int_outcome(lambda: math.comb(-1, 0)) == 1
    assert _int_outcome(lambda: math.comb(5, -1)) == 1
    assert _int_outcome(lambda: math.perm(5, -1)) == 1


def test_float_decomposition_and_rounding() -> None:
    assert _same(math.fabs(2.5), 2.5)
    assert _same(math.modf(2.5)[0], 0.5) and _same(math.modf(2.5)[1], 2.0)
    assert _same(math.fabs(-2.5), 2.5)
    assert _same(math.modf(-2.5)[0], -0.5) and _same(math.modf(-2.5)[1], -2.0)
    assert _same(math.fabs(0.0), 0.0)
    assert _same(math.modf(0.0)[0], 0.0) and _same(math.modf(0.0)[1], 0.0)
    assert _same(math.fabs(-0.0), 0.0)
    assert _same(math.modf(-0.0)[0], -0.0) and _same(math.modf(-0.0)[1], -0.0)
    assert _same(math.fabs(1e+300), 1e+300)
    assert _same(math.modf(1e+300)[0], 0.0) and _same(math.modf(1e+300)[1], 1e+300)
    assert _same(math.fabs(math.ldexp(0.5, -1073)), math.ldexp(0.5, -1073))
    assert _same(math.modf(math.ldexp(0.5, -1073))[0], math.ldexp(0.5, -1073)) and _same(math.modf(math.ldexp(0.5, -1073))[1], 0.0)
    assert _same(math.fabs(123456.789), 123456.789)
    assert _same(math.modf(123456.789)[0], 0.7890000000043074) and _same(math.modf(123456.789)[1], 123456.0)
    assert _same(math.fabs(math.inf), math.inf)
    assert _same(math.modf(math.inf)[0], 0.0) and _same(math.modf(math.inf)[1], math.inf)
    assert _same(math.fabs(-math.inf), math.inf)
    assert _same(math.modf(-math.inf)[0], -0.0) and _same(math.modf(-math.inf)[1], -math.inf)
    assert math.isnan(math.modf(math.nan)[0])
    assert _same(math.frexp(8.0)[0], 0.5) and math.frexp(8.0)[1] == 4
    assert _same(math.frexp(0.1)[0], 0.8) and math.frexp(0.1)[1] == -3
    assert _same(math.frexp(-3.5)[0], -0.875) and math.frexp(-3.5)[1] == 2
    assert _same(math.frexp(math.ldexp(0.5, -1073))[0], 0.5) and math.frexp(math.ldexp(0.5, -1073))[1] == -1073
    assert _same(math.frexp(1e+300)[0], 0.7466108948025751) and math.frexp(1e+300)[1] == 997
    assert _same(math.frexp(0.0)[0], 0.0) and math.frexp(0.0)[1] == 0
    assert _same(math.frexp(1.0)[0], 0.5) and math.frexp(1.0)[1] == 1
    assert _same(math.frexp(0.5)[0], 0.5) and math.frexp(0.5)[1] == 0
    assert _same(math.ldexp(0.5, 4), 8.0)
    assert _same(math.ldexp(1.0, -1074), math.ldexp(0.5, -1073))
    assert _same(math.ldexp(1.0, 1023), 8.98846567431158e+307)
    assert _same(math.ldexp(3.0, -2), 0.75)
    assert _same(math.ldexp(0.0, 100), 0.0)
    assert _same(math.ldexp(1.5, 0), 1.5)
    assert _same(math.ldexp(math.ldexp(0.5752618031559393, -1029), 20), 1.0485759999999968e-304)
    assert _outcome(lambda: math.ldexp(1.0, 2000)) == 2
    assert _same(math.copysign(1.0, -1.0), -1.0)
    assert _same(math.copysign(-2.0, 0.0), 2.0)
    assert _same(math.copysign(3.0, -0.0), -3.0)
    assert _same(math.copysign(0.0, -3.0), -0.0)
    assert _same(math.copysign(5.0, math.nan), 5.0)
    assert _same(math.fmod(5.5, 2.0), 1.5)
    assert _same(math.remainder(5.5, 2.0), -0.5)
    assert _same(math.fmod(-5.5, 2.0), -1.5)
    assert _same(math.remainder(-5.5, 2.0), 0.5)
    assert _same(math.fmod(5.5, -2.0), 1.5)
    assert _same(math.remainder(5.5, -2.0), -0.5)
    assert _same(math.fmod(1e+300, 7.0), 1.0)
    assert _same(math.remainder(1e+300, 7.0), 1.0)
    assert _same(math.fmod(3.0, 0.75), 0.0)
    assert _same(math.remainder(3.0, 0.75), 0.0)
    assert _outcome(lambda: math.fmod(1.0, 0.0)) == 1
    assert _outcome(lambda: math.fmod(math.inf, 1.0)) == 1
    assert _outcome(lambda: math.remainder(1.0, 0.0)) == 1
    assert math.trunc(2.5) == 2 and math.floor(2.5) == 2 and math.ceil(2.5) == 3
    assert math.trunc(-2.5) == -2 and math.floor(-2.5) == -3 and math.ceil(-2.5) == -2
    assert math.trunc(2.0) == 2 and math.floor(2.0) == 2 and math.ceil(2.0) == 2
    assert math.trunc(-0.3) == 0 and math.floor(-0.3) == -1 and math.ceil(-0.3) == 0
    assert math.trunc(1000000000000000.5) == 1000000000000000 and math.floor(1000000000000000.5) == 1000000000000000 and math.ceil(1000000000000000.5) == 1000000000000001
    assert math.trunc(0.0) == 0 and math.floor(0.0) == 0 and math.ceil(0.0) == 0
    assert _int_outcome(lambda: math.floor(math.nan)) == 1
    assert _int_outcome(lambda: math.ceil(math.inf)) == 2
    assert _int_outcome(lambda: math.trunc(-math.inf)) == 2
    assert _same(math.ulp(1.0), 2.220446049250313e-16)
    assert _same(math.ulp(0.0), math.ldexp(0.5, -1073))
    assert _same(math.ulp(-1.0), 2.220446049250313e-16)
    assert _same(math.ulp(1e-300), math.ldexp(0.5, -1048))
    assert _same(math.ulp(math.ldexp(0.5, -1073)), math.ldexp(0.5, -1073))
    assert _same(math.ulp(1e+300), 1.487016908477783e+284)
    assert _same(math.ulp(math.inf), math.inf)
    assert _same(math.nextafter(1.0, 2.0), 1.0000000000000002)
    assert _same(math.nextafter(1.0, 0.0), 0.9999999999999999)
    assert _same(math.nextafter(0.0, 1.0), math.ldexp(0.5, -1073))
    assert _same(math.nextafter(-1.0, 1.0), -0.9999999999999999)
    assert _same(math.nextafter(math.ldexp(0.5, -1073), 0.0), 0.0)
    assert _same(math.nextafter(1.0, 1.0), 1.0)
    assert _same(math.nextafter(1.7976931348623157e+308, math.inf), math.inf)
    assert _same(math.nextafter(1.0, 2.0, steps=3), 1.0000000000000007)
    assert _same(math.fma(2.0, 3.0, 4.0), 10.0)
    assert _same(math.fma(0.1, 10.0, -1.0), 5.551115123125783e-17)
    assert _outcome(lambda: math.fma(1e+308, 10.0, -1e+308)) == 2
    assert _same(math.fma(1.0000000000000002, 0.9999999999999998, -1.0), -4.930380657631324e-32)


def test_transcendental_functions() -> None:
    assert _close(math.sinh(0.0), 0.0)
    assert _close(math.sinh(0.5), 0.5210953054937474)
    assert _close(math.sinh(-0.5), -0.5210953054937474)
    assert _close(math.sinh(1.0), 1.1752011936438014)
    assert _close(math.sinh(-2.0), -3.6268604078470186)
    assert _close(math.sinh(10.0), 11013.232874703393)
    assert _close(math.sinh(1e-09), 1e-09)
    assert _close(math.sinh(20.0), 242582597.70489514)
    assert _close(math.sinh(-20.0), -242582597.70489514)
    assert _close(math.sinh(2.0), 3.6268604078470186)
    assert _close(math.cosh(0.0), 1.0)
    assert _close(math.cosh(0.5), 1.1276259652063807)
    assert _close(math.cosh(-0.5), 1.1276259652063807)
    assert _close(math.cosh(1.0), 1.5430806348152437)
    assert _close(math.cosh(-2.0), 3.7621956910836314)
    assert _close(math.cosh(10.0), 11013.232920103323)
    assert _close(math.cosh(1e-09), 1.0)
    assert _close(math.cosh(20.0), 242582597.70489514)
    assert _close(math.cosh(-20.0), 242582597.70489514)
    assert _close(math.cosh(2.0), 3.7621956910836314)
    assert _close(math.tanh(0.0), 0.0)
    assert _close(math.tanh(0.5), 0.46211715726000974)
    assert _close(math.tanh(-0.5), -0.46211715726000974)
    assert _close(math.tanh(1.0), 0.7615941559557649)
    assert _close(math.tanh(-2.0), -0.9640275800758169)
    assert _close(math.tanh(10.0), 0.9999999958776927)
    assert _close(math.tanh(1e-09), 1e-09)
    assert _close(math.tanh(20.0), 1.0)
    assert _close(math.tanh(-20.0), -1.0)
    assert _close(math.tanh(2.0), 0.9640275800758169)
    assert _close(math.asinh(0.0), 0.0)
    assert _close(math.asinh(0.5), 0.48121182505960347)
    assert _close(math.asinh(-0.5), -0.48121182505960347)
    assert _close(math.asinh(1.0), 0.881373587019543)
    assert _close(math.asinh(-2.0), -1.4436354751788103)
    assert _close(math.asinh(10.0), 2.99822295029797)
    assert _close(math.asinh(1e-09), 1e-09)
    assert _close(math.asinh(20.0), 3.6895038689889055)
    assert _close(math.asinh(-20.0), -3.6895038689889055)
    assert _close(math.asinh(2.0), 1.4436354751788103)
    assert _close(math.log1p(0.0), 0.0)
    assert _close(math.log1p(0.5), 0.4054651081081644)
    assert _close(math.log1p(-0.5), -0.6931471805599453)
    assert _close(math.log1p(1.0), 0.6931471805599453)
    assert _close(math.log1p(10.0), 2.3978952727983707)
    assert _close(math.log1p(1e-09), 9.999999995e-10)
    assert _close(math.log1p(20.0), 3.044522437723423)
    assert _close(math.log1p(2.0), 1.0986122886681098)
    assert _close(math.expm1(0.0), 0.0)
    assert _close(math.expm1(0.5), 0.6487212707001282)
    assert _close(math.expm1(-0.5), -0.39346934028736663)
    assert _close(math.expm1(1.0), 1.718281828459045)
    assert _close(math.expm1(-2.0), -0.8646647167633873)
    assert _close(math.expm1(10.0), 22025.465794806718)
    assert _close(math.expm1(1e-09), 1.0000000005000001e-09)
    assert _close(math.expm1(20.0), 485165194.4097903)
    assert _close(math.expm1(-20.0), -0.9999999979388464)
    assert _close(math.expm1(2.0), 6.38905609893065)
    assert _close(math.erf(0.0), 0.0)
    assert _close(math.erf(0.5), 0.5204998778130465)
    assert _close(math.erf(-0.5), -0.5204998778130465)
    assert _close(math.erf(1.0), 0.8427007929497149)
    assert _close(math.erf(-2.0), -0.9953222650189527)
    assert _close(math.erf(10.0), 1.0)
    assert _close(math.erf(1e-09), 1.1283791670955127e-09)
    assert _close(math.erf(20.0), 1.0)
    assert _close(math.erf(-20.0), -1.0)
    assert _close(math.erf(2.0), 0.9953222650189527)
    assert _close(math.erfc(0.0), 1.0)
    assert _close(math.erfc(0.5), 0.4795001221869534)
    assert _close(math.erfc(-0.5), 1.5204998778130465)
    assert _close(math.erfc(1.0), 0.1572992070502851)
    assert _close(math.erfc(-2.0), 1.9953222650189528)
    assert _close(math.erfc(10.0), 2.088487583762545e-45)
    assert _close(math.erfc(1e-09), 0.9999999988716208)
    assert _close(math.erfc(20.0), 5.395865611607901e-176)
    assert _close(math.erfc(-20.0), 2.0)
    assert _close(math.erfc(2.0), 0.004677734981047265)
    assert _close(math.sin(0.0), 0.0)
    assert _close(math.sin(0.5), 0.479425538604203)
    assert _close(math.sin(-0.5), -0.479425538604203)
    assert _close(math.sin(1.0), 0.8414709848078965)
    assert _close(math.sin(-2.0), -0.9092974268256817)
    assert _close(math.sin(10.0), -0.5440211108893698)
    assert _close(math.sin(1e-09), 1e-09)
    assert _close(math.sin(20.0), 0.9129452507276277)
    assert _close(math.sin(-20.0), -0.9129452507276277)
    assert _close(math.sin(2.0), 0.9092974268256817)
    assert _close(math.cos(0.0), 1.0)
    assert _close(math.cos(0.5), 0.8775825618903728)
    assert _close(math.cos(-0.5), 0.8775825618903728)
    assert _close(math.cos(1.0), 0.5403023058681398)
    assert _close(math.cos(-2.0), -0.4161468365471424)
    assert _close(math.cos(10.0), -0.8390715290764524)
    assert _close(math.cos(1e-09), 1.0)
    assert _close(math.cos(20.0), 0.40808206181339196)
    assert _close(math.cos(-20.0), 0.40808206181339196)
    assert _close(math.cos(2.0), -0.4161468365471424)
    assert _close(math.tan(0.0), 0.0)
    assert _close(math.tan(0.5), 0.5463024898437905)
    assert _close(math.tan(-0.5), -0.5463024898437905)
    assert _close(math.tan(1.0), 1.5574077246549023)
    assert _close(math.tan(-2.0), 2.185039863261519)
    assert _close(math.tan(10.0), 0.6483608274590866)
    assert _close(math.tan(1e-09), 1e-09)
    assert _close(math.tan(20.0), 2.237160944224742)
    assert _close(math.tan(-20.0), -2.237160944224742)
    assert _close(math.tan(2.0), -2.185039863261519)
    assert _close(math.exp(0.0), 1.0)
    assert _close(math.exp(0.5), 1.6487212707001282)
    assert _close(math.exp(-0.5), 0.6065306597126334)
    assert _close(math.exp(1.0), 2.718281828459045)
    assert _close(math.exp(-2.0), 0.1353352832366127)
    assert _close(math.exp(10.0), 22026.465794806718)
    assert _close(math.exp(1e-09), 1.000000001)
    assert _close(math.exp(20.0), 485165195.4097903)
    assert _close(math.exp(-20.0), 2.061153622438558e-09)
    assert _close(math.exp(2.0), 7.38905609893065)
    assert _close(math.exp2(0.0), 1.0)
    assert _close(math.exp2(0.5), 1.4142135623730951)
    assert _close(math.exp2(-0.5), 0.7071067811865476)
    assert _close(math.exp2(1.0), 2.0)
    assert _close(math.exp2(-2.0), 0.25)
    assert _close(math.exp2(10.0), 1024.0)
    assert _close(math.exp2(1e-09), 1.000000000693147)
    assert _close(math.exp2(20.0), 1048576.0)
    assert _close(math.exp2(-20.0), 9.5367431640625e-07)
    assert _close(math.exp2(2.0), 4.0)
    assert _close(math.cbrt(0.0), 0.0)
    assert _close(math.cbrt(0.5), 0.7937005259840997)
    assert _close(math.cbrt(-0.5), -0.7937005259840997)
    assert _close(math.cbrt(1.0), 1.0)
    assert _close(math.cbrt(-2.0), -1.259921049894873)
    assert _close(math.cbrt(10.0), 2.154434690031884)
    assert _close(math.cbrt(1e-09), 0.001)
    assert _close(math.cbrt(20.0), 2.7144176165949068)
    assert _close(math.cbrt(-20.0), -2.7144176165949068)
    assert _close(math.cbrt(2.0), 1.259921049894873)
    assert _outcome(lambda: math.acosh(0.5)) == 1
    assert _close(math.acosh(1.0), 0.0)
    assert _close(math.acosh(2.0), 1.3169578969248166)
    assert _outcome(lambda: math.acosh(-0.5)) == 1
    assert _outcome(lambda: math.acosh(0.999999)) == 1
    assert _close(math.atanh(0.5), 0.5493061443340549)
    assert _outcome(lambda: math.atanh(1.0)) == 1
    assert _outcome(lambda: math.atanh(2.0)) == 1
    assert _close(math.atanh(-0.5), -0.5493061443340549)
    assert _close(math.atanh(0.999999), 7.254328619247669)
    assert _close(math.asin(0.5), 0.5235987755982989)
    assert _close(math.asin(1.0), 1.5707963267948966)
    assert _outcome(lambda: math.asin(2.0)) == 1
    assert _close(math.asin(-0.5), -0.5235987755982989)
    assert _close(math.asin(0.999999), 1.569382113114652)
    assert _close(math.acos(0.5), 1.0471975511965979)
    assert _close(math.acos(1.0), 0.0)
    assert _outcome(lambda: math.acos(2.0)) == 1
    assert _close(math.acos(-0.5), 2.0943951023931957)
    assert _close(math.acos(0.999999), 0.0014142136802445852)
    assert _outcome(lambda: math.cosh(1000.0)) == 2
    assert _outcome(lambda: math.sinh(1000.0)) == 2
    assert _outcome(lambda: math.expm1(1000.0)) == 2
    assert _outcome(lambda: math.exp(1000.0)) == 2
    assert _outcome(lambda: math.exp2(2000.0)) == 2
    assert _outcome(lambda: math.log1p(-1.0)) == 1
    assert _outcome(lambda: math.log1p(-2.0)) == 1
    assert _outcome(lambda: math.sin(math.inf)) == 1
    assert _outcome(lambda: math.cos(-math.inf)) == 1
    assert _outcome(lambda: math.tan(math.inf)) == 1
    assert _outcome(lambda: math.atanh(1.0)) == 1
    assert _outcome(lambda: math.pow(0.0, -1.0)) == 1
    assert _outcome(lambda: math.pow(-8.0, 0.5)) == 1
    assert _outcome(lambda: math.pow(10.0, 400.0)) == 2
    assert _outcome(lambda: math.pow(2.0, 3.0)) == 0
    assert _outcome(lambda: math.pow(math.inf, 2.0)) == 0
    assert _outcome(lambda: math.exp(math.inf)) == 0
    assert _outcome(lambda: math.exp(-math.inf)) == 0
    assert _outcome(lambda: math.log(0.0)) == 1
    assert _outcome(lambda: math.sqrt(-1.0)) == 1
    assert math.pow(2.0, 10.0) == 1024.0
    assert math.pow(math.inf, 2.0) == math.inf
    assert math.exp(-math.inf) == 0.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_constants, test_constants.__name__)
    registry.add_test_method(test_hypot_and_dist_are_bit_identical, test_hypot_and_dist_are_bit_identical.__name__)
    registry.add_test_method(test_fsum, test_fsum.__name__)
    registry.add_test_method(test_prod_gcd_lcm, test_prod_gcd_lcm.__name__)
    registry.add_test_method(test_factorial_comb_perm, test_factorial_comb_perm.__name__)
    registry.add_test_method(test_float_decomposition_and_rounding, test_float_decomposition_and_rounding.__name__)
    registry.add_test_method(test_transcendental_functions, test_transcendental_functions.__name__)
