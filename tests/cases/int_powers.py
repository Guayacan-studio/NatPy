# natpy-test: kind=case expect=run
# summary: `x ** 2` and `x ** 3` of an int: exact up to the last one that fits, OverflowError past it (CPython's int is
#   wider there), the base evaluated once; the same through a variable exponent and `pow`, a `bool` and a parenthesised base
# exercises: operators-dunders.md
from __future__ import annotations

from test_registry import ITestRegistry


class Counter:
    calls: int

    def __init__(self) -> None:
        self.calls = 0

    def next(self) -> int:
        self.calls += 1
        return self.calls


def square(x: int) -> int:
    return x ** 2


def cube(x: int) -> int:
    return x ** 3


def power(x: int, n: int) -> int:
    return x ** n


def fits(f: int, x: int) -> bool:
    try:
        n = square(x) if f == 2 else cube(x)
        m = power(x, f)
        assert n == m
        return -(2 ** 62) * 2 <= n <= (2 ** 62 - 1) * 2 + 1
    except OverflowError:
        return False


def test_values() -> None:
    assert [square(x) for x in (-3, -1, 0, 1, 2, 3037000499, -3037000499)] == [
        9, 1, 0, 1, 4, 9223372030926249001, 9223372030926249001]
    assert [cube(x) for x in (-3, -1, 0, 1, 2, 2097151, -2097152)] == [
        -27, -1, 0, 1, 8, 9223358842721533951, -9223372036854775808]
    assert [power(3, n) for n in range(6)] == [1, 3, 9, 27, 81, 243] and power(-2, 63) == -9223372036854775808
    assert pow(7, 2) == 49 and pow(-7, 3) == -343 and True ** 2 == 1 and -3 ** 2 == -9 and (-3) ** 2 == 9
    counter = Counter()
    assert counter.next() ** 2 + counter.next() ** 3 == 9 and counter.calls == 2


def test_past_64_bits() -> None:
    assert fits(2, 3037000499) and not fits(2, 3037000500) and not fits(2, -3037000500) and not fits(2, 2 ** 62)
    assert fits(3, 2097151) and not fits(3, 2097152) and fits(3, -2097152) and not fits(3, -2097153)
    assert not fits(3, 2 ** 40) and not fits(3, -(2 ** 62))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_values, test_values.__name__)
    registry.add_test_method(test_past_64_bits, test_past_64_bits.__name__)
