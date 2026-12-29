# natpy-test: kind=case expect=run
# summary: datetime's CPython operator set, differential against the real
#   `datetime` module -- timedelta `/`, `//`, `%`, `*` and divmod() against a
#   timedelta, an int and a float (each result type CPython's own:
#   `td / td -> float`, `td // td -> int`, the rest timedelta), reflected
#   `int|float * td`, unary `-`/`+`/abs(), comparisons, and date/datetime
#   `+`/`-` with a timedelta on either side. Includes the round-half-even
#   ties of `td / int` and `td * float`.
# exercises: 05-stdlib/scope-triage.md (datetime row),
#   03-semantics/functions-and-calls.md §11

from __future__ import annotations

from datetime import date, datetime, timedelta

from test_registry import ITestRegistry


def us(td: timedelta) -> int:
    return (td.days * 86_400 + td.seconds) * 1_000_000 + td.microseconds


def test_timedelta_by_timedelta() -> None:
    elapsed = timedelta(milliseconds=150)
    duration = timedelta(milliseconds=600)
    ratio: float = elapsed / duration
    assert ratio == 0.25
    assert min(1.0, elapsed / duration) == 0.25
    assert duration * (elapsed / duration) == elapsed
    assert timedelta(days=5) / timedelta(days=2) == 2.5
    assert timedelta(days=-3) / timedelta(hours=12) == -6.0
    q: int = timedelta(days=7) // timedelta(days=2)
    assert q == 3
    assert timedelta(days=-7) // timedelta(days=2) == -4
    assert timedelta(days=7) % timedelta(days=2) == timedelta(days=1)
    assert timedelta(days=-7) % timedelta(days=2) == timedelta(days=1)
    advance, remaining = divmod(timedelta(days=7), timedelta(days=2))
    assert advance == 3
    assert remaining == timedelta(days=1)
    neg_q, neg_r = divmod(timedelta(seconds=-10), timedelta(seconds=3))
    assert neg_q == -4
    assert neg_r == timedelta(seconds=2)


def test_timedelta_by_number() -> None:
    hour = timedelta(hours=1)
    assert hour * 3 == timedelta(hours=3)
    assert hour * 1.5 == timedelta(minutes=90)
    assert 3 * hour == timedelta(hours=3)
    assert 0.25 * hour == timedelta(minutes=15)
    assert hour * -2 == timedelta(hours=-2)
    assert hour / 4 == timedelta(minutes=15)
    assert hour / 2.5 == timedelta(minutes=24)
    assert hour // 7 == timedelta(microseconds=514_285_714)
    assert timedelta(hours=-1) // 7 == timedelta(microseconds=-514_285_715)
    # round-half-even ties
    assert us(timedelta(microseconds=3) / 2) == 2
    assert us(timedelta(microseconds=5) / 2) == 2
    assert us(timedelta(microseconds=-5) / 2) == -2
    assert us(timedelta(microseconds=7) / 2) == 4
    assert us(timedelta(microseconds=3) * 0.5) == 2
    assert us(timedelta(microseconds=5) * 0.5) == 2
    assert us(timedelta(microseconds=10) / 4.0) == 2
    assert hour * True == hour
    assert hour / True == hour


def test_timedelta_unary_and_compare() -> None:
    d = timedelta(days=1, seconds=5)
    assert -d == timedelta(days=-1, seconds=-5)
    assert +d == d
    assert abs(-d) == d
    assert abs(d) == d
    assert timedelta(hours=1) < timedelta(hours=2)
    assert timedelta(hours=2) >= timedelta(minutes=120)
    assert timedelta(0) == timedelta()
    assert timedelta(minutes=1) != timedelta(seconds=61)
    assert str(timedelta(hours=1) / 3) == "0:20:00"
    assert str(timedelta(days=1) / 3) == "8:00:00"


def test_date_arithmetic() -> None:
    d = date(2024, 2, 28)
    assert d + timedelta(days=2) == date(2024, 3, 1)
    assert timedelta(days=2) + d == date(2024, 3, 1)
    assert d - timedelta(days=59) == date(2023, 12, 31)
    assert d - timedelta(hours=30) == date(2024, 2, 27)
    assert date(2024, 3, 1) - d == timedelta(days=2)
    span: timedelta = date(2025, 1, 1) - date(2024, 1, 1)
    assert span.days == 366


def test_datetime_arithmetic() -> None:
    dt = datetime(2024, 1, 31, 23, 30, 0)
    assert dt + timedelta(minutes=45) == datetime(2024, 2, 1, 0, 15, 0)
    assert timedelta(minutes=45) + dt == datetime(2024, 2, 1, 0, 15, 0)
    assert dt - timedelta(days=31) == datetime(2023, 12, 31, 23, 30, 0)
    assert dt - datetime(2024, 1, 31, 0, 0, 0) == timedelta(hours=23, minutes=30)
    later = dt + timedelta(hours=2)
    assert (later - dt) / timedelta(minutes=30) == 4.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_timedelta_by_timedelta, test_timedelta_by_timedelta.__name__)
    registry.add_test_method(test_timedelta_by_number, test_timedelta_by_number.__name__)
    registry.add_test_method(test_timedelta_unary_and_compare, test_timedelta_unary_and_compare.__name__)
    registry.add_test_method(test_date_arithmetic, test_date_arithmetic.__name__)
    registry.add_test_method(test_datetime_arithmetic, test_datetime_arithmetic.__name__)
