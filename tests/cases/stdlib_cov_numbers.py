# natpy-test: kind=case expect=run
# summary: math, statistics, random and time at their edges -- NaN and infinity in every function that lets them through,
#   overflow, integer products near 64 bits, too little data, refused arguments, and the module-level generators
# exercises: runtime/python/natpy_stdlib/math.py, runtime/python/natpy_stdlib/statistics.py, runtime/python/natpy_stdlib/random.py, runtime/python/natpy_stdlib/time.py

from __future__ import annotations
import math
import random
import statistics
import time
from typing import Callable
from test_registry import ITestRegistry


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except statistics.StatisticsError as e:
        return "StatisticsError: " + str(e)
    except ValueError as e:
        return "ValueError: " + str(e)
    except OverflowError as e:
        return "OverflowError"
    except ZeroDivisionError:
        return "ZeroDivisionError"
    except TypeError as e:
        return "TypeError: " + str(e)
    return "nothing"


def test_nan_and_infinity_pass_through() -> None:
    nan: float = math.nan
    inf: float = math.inf
    for f in (math.sin, math.exp, math.sqrt, math.log1p, math.ulp):
        assert math.isnan(f(nan))
    assert math.isnan(math.pow(nan, 2.0)) and math.isnan(math.pow(2.0, nan)) and math.pow(2.0, inf) == inf
    assert math.pow(inf, 2.0) == inf and math.pow(nan, 0.0) == 1.0
    assert math.isnan(math.fmod(inf, nan)) and math.isnan(math.fmod(nan, 0.0)) and math.fmod(5.0, inf) == 5.0
    assert math.isnan(math.remainder(inf, nan)) and math.isnan(math.remainder(nan, 0.0))
    assert _error(lambda: math.fmod(inf, 1.0)).startswith("ValueError") and _error(lambda: math.remainder(1.0, 0.0)).startswith("ValueError")
    assert math.frexp(inf) == (inf, 0) and math.isnan(math.frexp(nan)[0]) and math.frexp(0.0) == (0.0, 0)
    assert math.ldexp(inf, 3) == inf and math.isnan(math.ldexp(nan, 3)) and math.ldexp(0.0, 9) == 0.0
    assert math.ldexp(1.0, -10 ** 9) == 0.0 and _error(lambda: math.ldexp(1.0, 10 ** 9)) == "OverflowError"
    assert math.ulp(inf) == inf and math.ulp(1.7976931348623157e308) == 1.99584030953472e292 and math.ulp(-1.0) == 2.0 ** -52
    assert math.isnan(math.fma(nan, 1.0, 1.0)) and math.isnan(math.fma(1.0, nan, 1.0)) and math.isnan(math.fma(1.0, 1.0, nan))
    assert math.fma(inf, 1.0, 1.0) == inf and math.fma(1.0, inf, 1.0) == inf and math.fma(1.0, 1.0, -inf) == -inf
    assert _error(lambda: math.fma(1e308, 10.0, 0.0)) == "OverflowError"
    assert _error(lambda: math.fma(inf, 0.0, 0.0)).startswith("ValueError")
    assert not math.isclose(1.0, inf) and not math.isclose(inf, 1.0) and math.isclose(inf, inf) and not math.isclose(nan, nan)
    assert math.isnan(math.hypot(nan, 1.0)) and math.hypot(nan, -inf) == inf and math.hypot() == 0.0 and math.hypot(-3.0) == 3.0
    assert math.dist((1.0, 2.0), (4.0, 6.0)) == 5.0 and _error(lambda: math.dist((1.0,), (1.0, 2.0))).startswith("ValueError")


def test_logs_and_sums() -> None:
    assert math.log(8.0, 2.0) == 3.0 and _error(lambda: math.log(2.0, 1.0)) == "ZeroDivisionError"
    assert _error(lambda: math.log(2.0, -1.0)).startswith("ValueError") and _error(lambda: math.log(0.0)).startswith("ValueError")
    assert math.fsum([0.1] * 10) == 1.0 and math.fsum([1e308, 1.0, -1e308]) == 1.0 and math.fsum([1.0, 2.0 ** -60, 2.0 ** -53]) > 1.0
    assert math.fsum([math.inf, 1.0]) == math.inf and math.isnan(math.fsum([math.nan, 1.0])) and math.fsum([0.0]) == 0.0
    assert _error(lambda: math.fsum([math.inf, -math.inf])).startswith("ValueError")
    assert _error(lambda: math.fsum([1e308, 1e308])) == "OverflowError"


def test_sum_whose_first_parts_add_exactly() -> None:
    parts: list[float] = [2.161727821137838e+17, -2.220446049250313e-16, -3.410605131648481e-13, -2.161727821137838e+17]
    print(math.fsum(parts), math.fsum([-x for x in parts]))
    # Of the three parts these leave, the two largest add without an error.
    parts = [2.0 ** 60 + 2.0 ** 8, 2.0 ** 64, -(2.0 ** 64), -1.0000000000000002, -(2.0 ** 60)]
    print(math.fsum(parts), math.fsum([-x for x in parts]))


def test_integers() -> None:
    top: int = 0x7FFFFFFFFFFFFFFF
    low: int = -top - 1
    assert math.prod([low, 1]) == low and math.prod([1, low]) == low and math.prod([-1, top]) == -top
    assert math.prod([2 ** 31, -2 ** 32]) == low and math.prod([0, low]) == 0 and math.prod([low, 0]) == 0
    assert math.prod([-3, -5]) == 15 and math.prod([3, -5], start=2) == -30 and math.prod([0.5, 4.0], start=1.0) == 2.0
    assert math.lcm(-4, 6) == 12 and math.lcm(4, 0) == 0 and math.lcm() == 1 and math.gcd(-12, 18) == 6 and math.gcd() == 0
    for n in (0, 1, 2, 3, 4, 2 ** 52 - 1, 2 ** 53 + 1, 2 ** 62, 2 ** 62 - 1, top, 3037000499 ** 2, 3037000499 ** 2 - 1, 94906267 ** 2 - 1):
        root: int = math.isqrt(n)
        assert root * root <= n and (n - root * root) <= 2 * root
    assert math.trunc(-2.7) == -2 and _error(lambda: math.floor(math.inf)) == "OverflowError"
    assert _error(lambda: math.ceil(math.nan)).startswith("ValueError") and math.floor(-9223372036854775808.0) == low


def test_statistics_of_too_little() -> None:
    none: list[float] = []
    print(_error(lambda: statistics.fmean(none)))
    print(_error(lambda: statistics.geometric_mean(none))[:60])
    print(_error(lambda: statistics.harmonic_mean(none)))
    print(_error(lambda: statistics.median(none)))
    print(_error(lambda: statistics.median_low(none)))
    print(_error(lambda: statistics.median_high(none)))
    print(_error(lambda: statistics.median_grouped(none)))
    print(_error(lambda: statistics.quantiles([1.0, 2.0], n=0)))
    print(_error(lambda: statistics.covariance([1.0], [1.0, 2.0])))
    print(_error(lambda: statistics.covariance([1.0], [1.0])))
    print(_error(lambda: statistics.correlation([1.0], [1.0, 2.0])))
    print(_error(lambda: statistics.correlation([1.0], [1.0])))
    assert _error(lambda: statistics.correlation([1.0, 1.0], [1.0, 2.0])) == "StatisticsError: at least one of the inputs is constant"
    assert _error(lambda: statistics.correlation([1.0, 2.0], [3.0, 3.0])) == "StatisticsError: at least one of the inputs is constant"
    assert statistics.geometric_mean([0.0, 2.0]) == 0.0 and statistics.harmonic_mean([0.0, 2.0]) == 0.0
    assert statistics.median_grouped([1, 2, 2, 3, 3, 3]) == 2.5 and statistics.median_grouped([5]) == 5.0


def test_random_refusals() -> None:
    r: random.Random = random.Random(7)
    assert _error(lambda: r.randrange(0)).startswith("ValueError: empty range")
    assert _error(lambda: r.randrange(3, 3)).startswith("ValueError: empty range")
    assert _error(lambda: r.randrange(1, 9, -2)).startswith("ValueError: empty range")
    assert _error(lambda: r.randrange(1, 9, 0)).startswith("ValueError: zero step")
    assert _error(lambda: r.choices([1, 2], weights=[1.0, 1.0], cum_weights=[1.0, 2.0])).startswith("TypeError")
    assert _error(lambda: r.choices([1, 2], weights=[0.0, 0.0])).startswith("ValueError: Total of weights must be greater")
    assert _error(lambda: r.choices([1, 2], weights=[1.0, math.inf])).startswith("ValueError: Total of weights must be finite")
    assert _error(lambda: r.sample([1, 2], -1)).startswith("ValueError") and _error(lambda: r.sample([1, 2], 3)).startswith("ValueError")
    print(r.choices([1, 2, 3], cum_weights=[1.0, 1.0, 5.0], k=8), sorted(r.sample(range(90), 5)))
    # More draws than fit without meeting one twice.
    many: list[int] = r.sample(range(5000), 300)
    print(sum(many), len(set(many)))


def test_seeds_of_either_sign() -> None:
    for seed in [0, 5, -5, 2 ** 40, -(2 ** 40)]:
        print(seed, random.Random(seed).random())


def test_module_generator() -> None:
    random.seed(11)
    state = random.getstate()
    first: list[float] = [random.triangular(0.0, 2.0, 1.0), random.normalvariate(0.0, 1.0), random.lognormvariate(0.0, 1.0),
                          random.expovariate(2.0), random.paretovariate(3.0), random.weibullvariate(1.0, 2.0)]
    random.setstate(state)
    assert random.triangular(0.0, 2.0, 1.0) == first[0]
    print([f"{x:.12f}" for x in first])
    version, words, gauss = state
    signed: list[int] = [w - 4294967296 for w in words[:624]]
    signed.append(words[624])
    random.setstate((2, tuple(signed), gauss))
    assert random.triangular(0.0, 2.0, 1.0) == first[0]
    assert _error(lambda: random.setstate((1, words, gauss))).startswith("ValueError: state with version 1")


def test_time() -> None:
    assert _error(lambda: time.sleep(-1.0)) == "ValueError: sleep length must be non-negative"
    now: str = time.strftime("%Y")
    assert int(now) >= 2024 and len(time.asctime()) == 24 and len(time.ctime()) == 24
    assert time.asctime(time.gmtime(0.0)) == "Thu Jan  1 00:00:00 1970"
    assert time.asctime(time.gmtime(1000000000.0)) == "Sun Sep  9 01:46:40 2001"
    refused: str = ""
    try:
        time.gmtime(1e300)
    except OverflowError:
        refused = "OverflowError"
    except OSError:
        refused = "OSError"
    assert refused != ""


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_nan_and_infinity_pass_through, test_nan_and_infinity_pass_through.__name__)
    registry.add_test_method(test_logs_and_sums, test_logs_and_sums.__name__)
    registry.add_test_method(test_sum_whose_first_parts_add_exactly, test_sum_whose_first_parts_add_exactly.__name__)
    registry.add_test_method(test_integers, test_integers.__name__)
    registry.add_test_method(test_statistics_of_too_little, test_statistics_of_too_little.__name__)
    registry.add_test_method(test_random_refusals, test_random_refusals.__name__)
    registry.add_test_method(test_seeds_of_either_sign, test_seeds_of_either_sign.__name__)
    registry.add_test_method(test_module_generator, test_module_generator.__name__)
    registry.add_test_method(test_time, test_time.__name__)
