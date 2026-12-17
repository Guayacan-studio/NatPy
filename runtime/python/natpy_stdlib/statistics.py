"""statistics -- mathematical statistics of numeric data (docs/05-stdlib/modules.md's `statistics` row).

The common functions of CPython's `statistics`, in ordinary NatPy Python over
`math`: averages (``mean``, ``fmean``, ``geometric_mean``, ``harmonic_mean``,
``median``, ``median_low``, ``median_high``, ``median_grouped``, ``mode``,
``multimode``), spread (``pvariance``, ``variance``, ``pstdev``, ``stdev``),
``quantiles``, and ``covariance`` / ``correlation``. ``StatisticsError`` is a
``ValueError`` as in CPython and carries its messages.

Deviations from CPython:

- Numeric functions take ``Iterable[float]`` or ``Iterable[int]`` and return
  ``float`` (CPython returns the data's own type: ``mean([1, 2, 3])`` is the
  ``int`` ``2``; here ``2.0``, which compares equal). ``Decimal`` /
  ``Fraction`` data does not exist in NatPy.
- ``mean`` and the variance family sum with ``math.fsum`` (an exactly
  rounded sum) where CPython sums exactly as fractions and rounds once at the
  end, so a result can differ from CPython's in the last bit; results that
  are exactly representable agree.
- ``mode`` / ``multimode`` take any iterable of hashable values and return
  the first mode in encounter order, as CPython's do.
- ``NormalDist``, ``linear_regression`` and ``kde`` are not provided.
"""
from __future__ import annotations

import math
from typing import Iterable


class StatisticsError(ValueError):
    """A statistic that cannot be computed (empty data, mismatched lengths, ...)."""

    def __init__(self, msg: str) -> None:
        super().__init__(msg)


def _floats(data: Iterable[float] | Iterable[int]) -> list[float]:
    values: list[float] = []
    for x in data:
        values.append(float(x))
    return values


def fmean(data: Iterable[float] | Iterable[int]) -> float:
    """The arithmetic mean as a float (``StatisticsError`` for empty data)."""
    values: list[float] = _floats(data)
    if len(values) == 0:
        raise StatisticsError("fmean requires at least one data point")
    return math.fsum(values) / len(values)


def mean(data: Iterable[float] | Iterable[int]) -> float:
    """The arithmetic mean of *data* (``StatisticsError`` for empty data)."""
    values: list[float] = _floats(data)
    if len(values) == 0:
        raise StatisticsError("mean requires at least one data point")
    return math.fsum(values) / len(values)


def geometric_mean(data: Iterable[float] | Iterable[int]) -> float:
    """The geometric mean (``StatisticsError`` for empty or non-positive data)."""
    logs: list[float] = []
    for x in _floats(data):
        if x > 0.0:
            logs.append(math.log(x))
        elif x == 0.0:
            return 0.0
        else:
            raise StatisticsError("No negative inputs allowed")
    if len(logs) == 0:
        raise StatisticsError("geometric mean requires a non-empty dataset containing positive numbers")
    return math.exp(math.fsum(logs) / len(logs))


def harmonic_mean(data: Iterable[float] | Iterable[int]) -> float:
    """The harmonic mean (``StatisticsError`` for empty or negative data; any zero gives 0)."""
    values: list[float] = _floats(data)
    if len(values) == 0:
        raise StatisticsError("harmonic_mean requires at least one data point")
    reciprocals: list[float] = []
    for x in values:
        if x < 0.0:
            raise StatisticsError("harmonic mean does not support negative values")
        if x == 0.0:
            return 0.0
        reciprocals.append(1.0 / x)
    return len(values) / math.fsum(reciprocals)


def _sorted(data: Iterable[float] | Iterable[int]) -> list[float]:
    values: list[float] = _floats(data)
    values.sort()
    return values


def median(data: Iterable[float] | Iterable[int]) -> float:
    """The middle value, or the mean of the two middle values."""
    values: list[float] = _sorted(data)
    n: int = len(values)
    if n == 0:
        raise StatisticsError("no median for empty data")
    if n % 2 == 1:
        return values[n // 2]
    i: int = n // 2
    return (values[i - 1] + values[i]) / 2.0


def median_low(data: Iterable[float] | Iterable[int]) -> float:
    """The lower of the two middle values for even-sized data."""
    values: list[float] = _sorted(data)
    n: int = len(values)
    if n == 0:
        raise StatisticsError("no median for empty data")
    if n % 2 == 1:
        return values[n // 2]
    return values[n // 2 - 1]


def median_high(data: Iterable[float] | Iterable[int]) -> float:
    """The upper of the two middle values for even-sized data."""
    values: list[float] = _sorted(data)
    n: int = len(values)
    if n == 0:
        raise StatisticsError("no median for empty data")
    return values[n // 2]


def median_grouped(data: Iterable[float] | Iterable[int], interval: float = 1.0) -> float:
    """The median of grouped continuous data, interpolated within the median class of width *interval*."""
    values: list[float] = _sorted(data)
    n: int = len(values)
    if n == 0:
        raise StatisticsError("no median for empty data")
    x: float = values[n // 2]
    low: int = 0
    while low < n and values[low] < x:
        low += 1
    high: int = low
    while high < n and values[high] == x:
        high += 1
    lower_limit: float = x - interval / 2.0
    return lower_limit + interval * (n / 2.0 - low) / (high - low)


def mode[T](data: Iterable[T]) -> T:
    """The most common value; the first one met among equals (``StatisticsError`` for empty data)."""
    modes: list[T] = multimode(data)
    if len(modes) == 0:
        raise StatisticsError("no mode for empty data")
    return modes[0]


def multimode[T](data: Iterable[T]) -> list[T]:
    """Every most-common value, in the order first met (``[]`` for empty data)."""
    counts: dict[T, int] = {}
    order: list[T] = []
    for item in data:
        if item in counts:
            counts[item] += 1
        else:
            counts[item] = 1
            order.append(item)
    best: int = 0
    for item in order:
        if counts[item] > best:
            best = counts[item]
    result: list[T] = []
    for item in order:
        if counts[item] == best:
            result.append(item)
    return result


def _sum_squared_deviations(values: list[float], center: float) -> float:
    squares: list[float] = []
    for x in values:
        d: float = x - center
        squares.append(d * d)
    return math.fsum(squares)


def pvariance(data: Iterable[float] | Iterable[int], mu: float | None = None) -> float:
    """The population variance (``StatisticsError`` for empty data); *mu* is the mean if known."""
    values: list[float] = _floats(data)
    n: int = len(values)
    if n < 1:
        raise StatisticsError("pvariance requires at least one data point")
    center: float = math.fsum(values) / n if mu is None else mu
    return _sum_squared_deviations(values, center) / n


def variance(data: Iterable[float] | Iterable[int], xbar: float | None = None) -> float:
    """The sample variance (``StatisticsError`` for fewer than two points); *xbar* is the mean if known."""
    values: list[float] = _floats(data)
    n: int = len(values)
    if n < 2:
        raise StatisticsError("variance requires at least two data points")
    center: float = math.fsum(values) / n if xbar is None else xbar
    return _sum_squared_deviations(values, center) / (n - 1)


def pstdev(data: Iterable[float] | Iterable[int], mu: float | None = None) -> float:
    """The population standard deviation."""
    return math.sqrt(pvariance(data, mu))


def stdev(data: Iterable[float] | Iterable[int], xbar: float | None = None) -> float:
    """The sample standard deviation."""
    return math.sqrt(variance(data, xbar))


def quantiles(data: Iterable[float] | Iterable[int], n: int = 4, method: str = "exclusive") -> list[float]:
    """Cut points dividing *data* into *n* equal-probability groups (``"exclusive"`` or ``"inclusive"``)."""
    if n < 1:
        raise StatisticsError("n must be at least 1")
    values: list[float] = _sorted(data)
    ld: int = len(values)
    if ld < 2:
        if ld == 1:
            repeated: list[float] = []
            r: int = 1
            while r < n:
                repeated.append(values[0])
                r += 1
            return repeated
        raise StatisticsError("must have at least one data point")
    result: list[float] = []
    if method == "inclusive":
        m: int = ld - 1
        i: int = 1
        while i < n:
            j: int = (i * m) // n
            delta: int = (i * m) % n
            result.append((values[j] * (n - delta) + values[j + 1] * delta) / n)
            i += 1
        return result
    if method == "exclusive":
        m2: int = ld + 1
        k: int = 1
        while k < n:
            j2: int = (k * m2) // n
            if j2 < 1:
                j2 = 1
            elif j2 > ld - 1:
                j2 = ld - 1
            delta2: int = k * m2 - j2 * n
            result.append((values[j2 - 1] * (n - delta2) + values[j2] * delta2) / n)
            k += 1
        return result
    raise ValueError("Unknown method: " + repr(method))


def covariance(x: Iterable[float] | Iterable[int], y: Iterable[float] | Iterable[int]) -> float:
    """The sample covariance of two equal-length inputs."""
    xs: list[float] = _floats(x)
    ys: list[float] = _floats(y)
    n: int = len(xs)
    if n != len(ys):
        raise StatisticsError("covariance requires that both inputs have same number of data points")
    if n < 2:
        raise StatisticsError("covariance requires at least two data points")
    xbar: float = math.fsum(xs) / n
    ybar: float = math.fsum(ys) / n
    products: list[float] = []
    i: int = 0
    while i < n:
        products.append((xs[i] - xbar) * (ys[i] - ybar))
        i += 1
    return math.fsum(products) / (n - 1)


def correlation(x: Iterable[float] | Iterable[int], y: Iterable[float] | Iterable[int]) -> float:
    """Pearson's correlation coefficient of two equal-length inputs."""
    xs: list[float] = _floats(x)
    ys: list[float] = _floats(y)
    n: int = len(xs)
    if n != len(ys):
        raise StatisticsError("correlation requires that both inputs have same number of data points")
    if n < 2:
        raise StatisticsError("correlation requires at least two data points")
    xbar: float = math.fsum(xs) / n
    ybar: float = math.fsum(ys) / n
    sxy: float = 0.0
    sxx: float = 0.0
    syy: float = 0.0
    parts_xy: list[float] = []
    parts_xx: list[float] = []
    parts_yy: list[float] = []
    i: int = 0
    while i < n:
        dx: float = xs[i] - xbar
        dy: float = ys[i] - ybar
        parts_xy.append(dx * dy)
        parts_xx.append(dx * dx)
        parts_yy.append(dy * dy)
        i += 1
    sxy = math.fsum(parts_xy)
    sxx = math.fsum(parts_xx)
    syy = math.fsum(parts_yy)
    if sxx == 0.0 or syy == 0.0:
        raise StatisticsError("at least one of the inputs is constant")
    return sxy / math.sqrt(sxx * syy)
