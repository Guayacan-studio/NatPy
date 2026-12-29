# natpy-test: kind=case expect=run
# summary: statistics against the CPython oracle: mean/fmean/geometric_mean/harmonic_mean/median(+low/high/grouped)/
#          mode/multimode/pvariance/variance/pstdev/stdev/quantiles/covariance/correlation and StatisticsError
# exercises: runtime/python/natpy_stdlib/statistics.py
#
# The expected values are what a live CPython computes. NatPy sums with math.fsum where CPython sums exactly as
# fractions, so results are compared to 1e-12 relative rather than bit for bit.

from __future__ import annotations
import statistics
from test_registry import ITestRegistry


def _close(a: float, b: float) -> bool:
    if a == b:
        return True
    return abs(a - b) <= 1e-12 * max(abs(a), abs(b))


def test_averages() -> None:
    assert _close(statistics.mean([1, 2, 3, 4, 5]), 3.0)
    assert _close(statistics.fmean([1, 2, 3, 4, 5]), 3.0)
    assert _close(statistics.median([1, 2, 3, 4, 5]), 3.0)
    assert _close(statistics.median_low([1, 2, 3, 4, 5]), 3.0)
    assert _close(statistics.median_high([1, 2, 3, 4, 5]), 3.0)
    assert _close(statistics.mean([2.5, 3.5, 4.0, 9.25]), 4.8125)
    assert _close(statistics.fmean([2.5, 3.5, 4.0, 9.25]), 4.8125)
    assert _close(statistics.median([2.5, 3.5, 4.0, 9.25]), 3.75)
    assert _close(statistics.median_low([2.5, 3.5, 4.0, 9.25]), 3.5)
    assert _close(statistics.median_high([2.5, 3.5, 4.0, 9.25]), 4.0)
    assert _close(statistics.mean([1, 2, 3, 4]), 2.5)
    assert _close(statistics.fmean([1, 2, 3, 4]), 2.5)
    assert _close(statistics.median([1, 2, 3, 4]), 2.5)
    assert _close(statistics.median_low([1, 2, 3, 4]), 2.0)
    assert _close(statistics.median_high([1, 2, 3, 4]), 3.0)
    assert _close(statistics.mean([10]), 10.0)
    assert _close(statistics.fmean([10]), 10.0)
    assert _close(statistics.median([10]), 10.0)
    assert _close(statistics.median_low([10]), 10.0)
    assert _close(statistics.median_high([10]), 10.0)
    assert _close(statistics.mean([0.1, 0.2, 0.3, 0.4]), 0.25)
    assert _close(statistics.fmean([0.1, 0.2, 0.3, 0.4]), 0.25)
    assert _close(statistics.median([0.1, 0.2, 0.3, 0.4]), 0.25)
    assert _close(statistics.median_low([0.1, 0.2, 0.3, 0.4]), 0.2)
    assert _close(statistics.median_high([0.1, 0.2, 0.3, 0.4]), 0.3)
    assert _close(statistics.mean([-5, 5, 10, 20, 100]), 26.0)
    assert _close(statistics.fmean([-5, 5, 10, 20, 100]), 26.0)
    assert _close(statistics.median([-5, 5, 10, 20, 100]), 10.0)
    assert _close(statistics.median_low([-5, 5, 10, 20, 100]), 10.0)
    assert _close(statistics.median_high([-5, 5, 10, 20, 100]), 10.0)
    assert _close(statistics.mean([1, 1, 2, 3, 5, 8, 13, 21]), 6.75)
    assert _close(statistics.fmean([1, 1, 2, 3, 5, 8, 13, 21]), 6.75)
    assert _close(statistics.median([1, 1, 2, 3, 5, 8, 13, 21]), 4.0)
    assert _close(statistics.median_low([1, 1, 2, 3, 5, 8, 13, 21]), 3.0)
    assert _close(statistics.median_high([1, 1, 2, 3, 5, 8, 13, 21]), 5.0)
    assert _close(statistics.mean([3.0, 1.0, 2.0]), 2.0)
    assert _close(statistics.fmean([3.0, 1.0, 2.0]), 2.0)
    assert _close(statistics.median([3.0, 1.0, 2.0]), 2.0)
    assert _close(statistics.median_low([3.0, 1.0, 2.0]), 2.0)
    assert _close(statistics.median_high([3.0, 1.0, 2.0]), 2.0)
    assert _close(statistics.geometric_mean([1, 2, 3, 4, 5]), 2.6051710846973517)
    assert _close(statistics.harmonic_mean([1, 2, 3, 4, 5]), 2.18978102189781)
    assert _close(statistics.geometric_mean([2.5, 3.5, 4.0, 9.25]), 4.241822039577637)
    assert _close(statistics.harmonic_mean([2.5, 3.5, 4.0, 9.25]), 3.8320695394858517)
    assert _close(statistics.geometric_mean([1, 4, 9, 16]), 4.898979485566357)
    assert _close(statistics.harmonic_mean([1, 4, 9, 16]), 2.8097560975609754)
    assert _close(statistics.geometric_mean([0.5, 8.0, 2.0]), 2.0)
    assert _close(statistics.harmonic_mean([0.5, 8.0, 2.0]), 1.1428571428571428)
    assert _close(statistics.median_grouped([1, 2, 2, 3, 3, 3, 4], 1), 2.6666666666666665)
    assert _close(statistics.median_grouped([52, 52, 53, 54], 1), 52.5)
    assert _close(statistics.median_grouped([1, 3, 3, 5, 7, 7, 7, 9], 2), 6.0)
    assert _close(statistics.median_grouped([1, 2, 3], 1), 2.0)


def test_mode_and_multimode() -> None:
    assert statistics.mode([1, 1, 2, 3, 3]) == 1
    assert statistics.multimode([1, 1, 2, 3, 3]) == [1, 3]
    assert statistics.mode([5, 5, 5, 2]) == 5
    assert statistics.multimode([5, 5, 5, 2]) == [5]
    assert statistics.mode([1]) == 1
    assert statistics.multimode([1]) == [1]
    assert statistics.mode([4, 4, 1, 1, 2]) == 4
    assert statistics.multimode([4, 4, 1, 1, 2]) == [4, 1]
    assert statistics.mode(['red', 'blue', 'blue', 'red', 'green', 'red']) == 'red'
    assert statistics.multimode(['a', 'b', 'b', 'a', 'c']) == ['a', 'b']
    empty_ints: list[int] = []
    assert statistics.multimode(empty_ints) == []


def test_spread() -> None:
    assert _close(statistics.pvariance([2.75, 1.75, 1.25, 0.25, 0.5, 1.25, 3.5]), 1.1760204081632653)
    assert _close(statistics.variance([2.75, 1.75, 1.25, 0.25, 0.5, 1.25, 3.5]), 1.3720238095238095)
    assert _close(statistics.pstdev([2.75, 1.75, 1.25, 0.25, 0.5, 1.25, 3.5]), 1.084444746477784)
    assert _close(statistics.stdev([2.75, 1.75, 1.25, 0.25, 0.5, 1.25, 3.5]), 1.171334200612195)
    assert _close(statistics.pvariance([1, 2, 3, 4]), 1.25)
    assert _close(statistics.variance([1, 2, 3, 4]), 1.6666666666666667)
    assert _close(statistics.pstdev([1, 2, 3, 4]), 1.118033988749895)
    assert _close(statistics.stdev([1, 2, 3, 4]), 1.2909944487358056)
    assert _close(statistics.pvariance([1.5, 2.5, 2.5, 2.75, 3.25, 4.75]), 0.9739583333333334)
    assert _close(statistics.variance([1.5, 2.5, 2.5, 2.75, 3.25, 4.75]), 1.16875)
    assert _close(statistics.pstdev([1.5, 2.5, 2.5, 2.75, 3.25, 4.75]), 0.986893273527251)
    assert _close(statistics.stdev([1.5, 2.5, 2.5, 2.75, 3.25, 4.75]), 1.0810874155219827)
    assert _close(statistics.pvariance([10, 10, 10.5]), 0.05555555555555555)
    assert _close(statistics.variance([10, 10, 10.5]), 0.08333333333333333)
    assert _close(statistics.pstdev([10, 10, 10.5]), 0.23570226039551584)
    assert _close(statistics.stdev([10, 10, 10.5]), 0.28867513459481287)
    assert _close(statistics.pvariance([-3, 0, 3, 6]), 11.25)
    assert _close(statistics.variance([-3, 0, 3, 6]), 15.0)
    assert _close(statistics.pstdev([-3, 0, 3, 6]), 3.3541019662496847)
    assert _close(statistics.stdev([-3, 0, 3, 6]), 3.872983346207417)
    assert _close(statistics.pvariance([1, 2, 3, 4], 2.5), 1.25)
    assert _close(statistics.variance([1, 2, 3, 4], 2.5), 1.6666666666666667)


def test_quantiles_and_correlation() -> None:
    q = statistics.quantiles([1, 2, 3, 4, 5, 6, 7, 8, 9], n=4)
    e = [2.5, 5.0, 7.5]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([1, 2, 3, 4, 5, 6, 7, 8, 9], n=4, method='inclusive')
    e2 = [3.0, 5.0, 7.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([1, 2, 3, 4, 5, 6, 7, 8, 9], n=10)
    e = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([1, 2, 3, 4, 5, 6, 7, 8, 9], n=10, method='inclusive')
    e2 = [1.8, 2.6, 3.4, 4.2, 5.0, 5.8, 6.6, 7.4, 8.2]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([1, 2, 3, 4, 5, 6, 7, 8, 9], n=2)
    e = [5.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([1, 2, 3, 4, 5, 6, 7, 8, 9], n=2, method='inclusive')
    e2 = [5.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([0.5, 1.5, 4.0, 9.0, 2.0, 7.5], n=4)
    e = [1.25, 3.0, 7.875]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([0.5, 1.5, 4.0, 9.0, 2.0, 7.5], n=4, method='inclusive')
    e2 = [1.625, 3.0, 6.625]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([0.5, 1.5, 4.0, 9.0, 2.0, 7.5], n=10)
    e = [0.2, 0.9, 1.55, 1.9, 3.0, 4.7, 7.15, 8.4, 9.45]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([0.5, 1.5, 4.0, 9.0, 2.0, 7.5], n=10, method='inclusive')
    e2 = [1.0, 1.5, 1.75, 2.0, 3.0, 4.0, 5.75, 7.5, 8.25]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([0.5, 1.5, 4.0, 9.0, 2.0, 7.5], n=2)
    e = [3.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([0.5, 1.5, 4.0, 9.0, 2.0, 7.5], n=2, method='inclusive')
    e2 = [3.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([100, 200], n=4)
    e = [75.0, 150.0, 225.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([100, 200], n=4, method='inclusive')
    e2 = [125.0, 150.0, 175.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([100, 200], n=10)
    e = [30.0, 60.0, 90.0, 120.0, 150.0, 180.0, 210.0, 240.0, 270.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([100, 200], n=10, method='inclusive')
    e2 = [110.0, 120.0, 130.0, 140.0, 150.0, 160.0, 170.0, 180.0, 190.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([100, 200], n=2)
    e = [150.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([100, 200], n=2, method='inclusive')
    e2 = [150.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([42], n=4)
    e = [42.0, 42.0, 42.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([42], n=4, method='inclusive')
    e2 = [42.0, 42.0, 42.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([42], n=10)
    e = [42.0, 42.0, 42.0, 42.0, 42.0, 42.0, 42.0, 42.0, 42.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([42], n=10, method='inclusive')
    e2 = [42.0, 42.0, 42.0, 42.0, 42.0, 42.0, 42.0, 42.0, 42.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    q = statistics.quantiles([42], n=2)
    e = [42.0]
    assert len(q) == len(e) and all(_close(q[i], e[i]) for i in range(len(e)))
    q2 = statistics.quantiles([42], n=2, method='inclusive')
    e2 = [42.0]
    assert len(q2) == len(e2) and all(_close(q2[i], e2[i]) for i in range(len(e2)))
    assert _close(statistics.covariance([1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 1, 2, 3, 1, 2, 3]), 0.75)
    assert _close(statistics.correlation([1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 1, 2, 3, 1, 2, 3]), 0.31622776601683794)
    assert _close(statistics.correlation([1, 2, 3], [2, 4, 6.5]), 0.9979487157886733)


def _is_statistics_error(kind: int) -> bool:
    empty_ints: list[int] = []
    try:
        if kind == 0:
            statistics.mean(empty_ints)
        elif kind == 1:
            statistics.median(empty_ints)
        elif kind == 2:
            statistics.variance([1])
        elif kind == 3:
            statistics.pvariance(empty_ints)
        elif kind == 4:
            statistics.mode(empty_ints)
        elif kind == 5:
            statistics.quantiles(empty_ints)
        elif kind == 6:
            statistics.geometric_mean([1, -1])
        elif kind == 7:
            statistics.harmonic_mean([1, -1])
        elif kind == 8:
            statistics.correlation([1, 2, 3], [4, 4, 4])
    except statistics.StatisticsError:
        return True
    return False


def _is_value_error() -> bool:
    empty_ints: list[int] = []
    try:
        statistics.mean(empty_ints)
    except ValueError:
        return True
    return False


def test_errors() -> None:
    kind: int = 0
    while kind < 9:
        assert _is_statistics_error(kind)
        kind += 1
    assert _is_value_error()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_averages, test_averages.__name__)
    registry.add_test_method(test_mode_and_multimode, test_mode_and_multimode.__name__)
    registry.add_test_method(test_spread, test_spread.__name__)
    registry.add_test_method(test_quantiles_and_correlation, test_quantiles_and_correlation.__name__)
    registry.add_test_method(test_errors, test_errors.__name__)
