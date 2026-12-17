# natpy-test: kind=native-only expect=run
# summary: datetime -- naive date/datetime/timedelta value types over the
#   64-bit microsecond/ordinal tick model. Calendar math anchored to known
#   proleptic-Gregorian constants (ordinals, weekdays), plus ymd round-trip,
#   full timedelta arithmetic, date/datetime arithmetic, isoformat /
#   fromisoformat, replace, min/max, and ValueError on bad fields.
# exercises: docs/05-stdlib/modules.md §9 (datetime row)
#
# Construction is now via CPython's real calendar-component constructors --
# `date(y, m, d)`, `datetime(y, m, d, hh, mm, ss, us)`,
# `timedelta(days=, seconds=, ...)` -- made possible by
# `@dataclass(frozen=True, init=False)` + a hand-written `__init__` on the
# flat `@value_type` struct (value-vs-reference.md §2a).
#
# Field access that CPython exposes as attributes is now real `@property`
# (`d.year`, `td.days`, `dt.microsecond` -- no call), matching CPython.
# Still `native-only`, not a differential `kind=case` fixture, because
# datetime.py deliberately diverges from CPython's real `datetime` API in
# other ways (see that module's docstring): `min`/`max`/`resolution` are
# classmethods (not class attributes), `datetime.date()` is spelled
# `to_date()`, and `total_microseconds()` / `_from_struct` are
# NatPy-only. None of that reconciles with a real `python3` oracle run.
#
# Uses `from datetime import ...` and calls the classes unqualified; the
# module-qualified spellings (`datetime.date.fromordinal(...)`) are covered by
# `tests/multi/module_qualified_references`.

from __future__ import annotations

import time
from datetime import MAXYEAR, MINYEAR, date, datetime, timedelta


def _abs_i(n: int) -> int:
    return -n if n < 0 else n


# ---- calendar constants -------------------------------------------------

def test_ordinal_anchors() -> None:
    assert date(1, 1, 1).toordinal() == 1
    assert date(1970, 1, 1).toordinal() == 719163
    assert date(2000, 1, 1).toordinal() == 730120
    assert date(9999, 12, 31).toordinal() == 3652059
    assert date.max().toordinal() == 3652059
    assert date.min().toordinal() == 1


def test_weekday_anchors() -> None:
    # Monday == 0. 0001-01-01 is a Monday in the proleptic Gregorian calendar.
    assert date(1, 1, 1).weekday() == 0
    assert date(1970, 1, 1).weekday() == 3     # Thursday
    assert date(2000, 1, 1).weekday() == 5     # Saturday
    assert date(2024, 1, 1).weekday() == 0     # Monday
    assert date(2024, 1, 1).isoweekday() == 1


def test_ymd_round_trip() -> None:
    d1: date = date(2023, 8, 15)
    assert d1.year == 2023
    assert d1.month == 8
    assert d1.day == 15
    d2: date = date(2020, 2, 29)     # leap day
    assert d2.year == 2020
    assert d2.month == 2
    assert d2.day == 29
    d3: date = date(1, 12, 31)
    assert d3.month == 12 and d3.day == 31
    # every month boundary of a leap and a non-leap year survives the trip
    m: int = 1
    while m <= 12:
        leap_d: date = date(2000, m, 28)
        assert leap_d.month == m and leap_d.day == 28
        plain_d: date = date(2001, m, 28)
        assert plain_d.month == m and plain_d.day == 28
        m += 1


def test_bad_fields_raise() -> None:
    raised: int = 0
    try:
        date(2023, 2, 29)          # 2023 not leap
    except ValueError:
        raised += 1
    try:
        date(2020, 13, 1)
    except ValueError:
        raised += 1
    try:
        date(0, 1, 1)
    except ValueError:
        raised += 1
    try:
        datetime(2020, 1, 1, 24, 0, 0)
    except ValueError:
        raised += 1
    try:
        datetime(2020, 1, 1, 0, 0, 0, 1_000_000)
    except ValueError:
        raised += 1
    assert raised == 5


# ---- timedelta --------------------------------------------------------

def test_timedelta_components() -> None:
    td: timedelta = timedelta(days=1, hours=2, minutes=3, seconds=4, microseconds=5)
    assert td.total_microseconds() == 93784000005
    assert td.days == 1
    assert td.seconds == 7384
    assert td.microseconds == 5
    assert td.total_seconds() == 93784.000005

    neg: timedelta = timedelta(seconds=-1)
    assert neg.days == -1
    assert neg.seconds == 86399
    assert neg.microseconds == 0


def test_timedelta_str() -> None:
    assert str(timedelta(minutes=90)) == "1:30:00"
    assert str(timedelta(hours=25)) == "1 day, 1:00:00"
    assert str(timedelta(days=-1)) == "-1 day, 0:00:00"
    assert str(timedelta(seconds=-1)) == "-1 day, 23:59:59"
    assert str(timedelta(seconds=1, microseconds=5)) == "0:00:01.000005"
    assert str(timedelta(days=2, hours=3)) == "2 days, 3:00:00"


def test_timedelta_arithmetic() -> None:
    a: timedelta = timedelta(days=2, hours=6)
    b: timedelta = timedelta(hours=18)
    assert (a + b).total_microseconds() == timedelta(days=3).total_microseconds()
    assert (a - b).total_microseconds() == timedelta(days=1, hours=12).total_microseconds()
    assert (-a).total_microseconds() == -a.total_microseconds()
    neg3: timedelta = timedelta(days=-3)
    assert abs(neg3).total_microseconds() == timedelta(days=3).total_microseconds()
    assert (timedelta(hours=1) * 3.0).total_microseconds() == \
        timedelta(hours=3).total_microseconds()
    assert (3.0 * timedelta(hours=1)).total_microseconds() == \
        timedelta(hours=3).total_microseconds()
    assert (timedelta(hours=3) / 2.0).total_microseconds() == \
        timedelta(minutes=90).total_microseconds()


def test_timedelta_div_mod() -> None:
    d7: timedelta = timedelta(days=7)
    d2: timedelta = timedelta(days=2)
    assert d7 // d2 == 3
    assert (d7 % d2).total_microseconds() == timedelta(days=1).total_microseconds()
    assert timedelta(days=5) / timedelta(days=2) == 2.5
    # divmod(timedelta, timedelta) -> tuple[int, timedelta], timedelta's own __divmod__.
    advance, remaining = divmod(d7, d2)
    assert advance == 3
    assert remaining.total_microseconds() == timedelta(days=1).total_microseconds()


def test_timedelta_compare_and_bool() -> None:
    assert timedelta(days=1) < timedelta(days=2)
    assert timedelta(days=2) >= timedelta(days=2)
    assert timedelta(days=1) == timedelta(hours=24)
    assert timedelta(days=1) != timedelta(days=2)
    assert timedelta().total_microseconds() == 0
    assert timedelta(microseconds=1).total_microseconds() == 1
    assert not timedelta().__bool__()
    assert timedelta(microseconds=1).__bool__()
    assert timedelta.resolution().total_microseconds() == 1


def test_timedelta_hashable() -> None:
    seen: set[timedelta] = set()
    seen.add(timedelta(days=1))
    seen.add(timedelta(hours=24))
    assert len(seen) == 1
    assert timedelta(days=1) in seen
    table: dict[timedelta, int] = {}
    table[timedelta(minutes=5)] = 7
    assert table[timedelta(seconds=300)] == 7


# ---- date arithmetic ------------------------------------------------

def test_date_arithmetic() -> None:
    jan1: date = date(2020, 1, 1)
    feb1: date = jan1 + timedelta(days=31)
    assert feb1.month == 2 and feb1.day == 1
    # 2020 is a leap year -> February has 29 days
    span: timedelta = date(2020, 3, 1) - date(2020, 2, 1)
    assert span.days == 29
    # subtract a timedelta via the documented `d + (-td)` idiom
    back: date = feb1 + (-timedelta(days=31))
    assert back == jan1
    assert date(2020, 1, 31) + timedelta(days=1) == date(2020, 2, 1)


def test_date_iso_and_replace() -> None:
    d: date = date(2023, 4, 5)
    assert d.isoformat() == "2023-04-05"
    assert str(d) == "2023-04-05"
    assert d.replace(month=12, day=25) == date(2023, 12, 25)
    assert d.replace(year=2024) == date(2024, 4, 5)
    assert date.fromordinal(730120) == date(2000, 1, 1)


# ---- datetime -------------------------------------------------------

def test_datetime_components() -> None:
    dt: datetime = datetime(2023, 8, 15, 14, 30, 45, 123456)
    assert dt.year == 2023
    assert dt.month == 8
    assert dt.day == 15
    assert dt.hour == 14
    assert dt.minute == 30
    assert dt.second == 45
    assert dt.microsecond == 123456
    assert dt.weekday() == 1                    # 2023-08-15 is a Tuesday
    assert dt.to_date() == date(2023, 8, 15)
    assert dt.toordinal() == date(2023, 8, 15).toordinal()


def test_datetime_min_max() -> None:
    hi: datetime = datetime.max()
    assert hi.year == 9999 and hi.month == 12 and hi.day == 31
    assert hi.hour == 23 and hi.minute == 59 and hi.second == 59
    assert hi.microsecond == 999999
    lo: datetime = datetime.min()
    assert lo.year == 1 and lo.month == 1 and lo.day == 1
    assert lo.us == 0


def test_datetime_arithmetic() -> None:
    base: datetime = datetime(2020, 6, 15, 12, 0, 0, 0)
    moved: datetime = base + timedelta(days=10, hours=5, minutes=30)
    assert moved.day == 25
    assert moved.hour == 17 and moved.minute == 30
    diff: timedelta = datetime(2020, 6, 25, 12, 0, 0, 0) - datetime(2020, 6, 15, 6, 30, 0, 0)
    assert diff.days == 10
    assert diff.seconds == 5 * 3600 + 30 * 60
    # crossing a month boundary
    cross: datetime = datetime(2020, 1, 31, 23, 0, 0, 0) + timedelta(hours=2)
    assert cross.month == 2 and cross.day == 1 and cross.hour == 1


def test_datetime_compare() -> None:
    a: datetime = datetime(2020, 6, 15, 12, 0, 0, 0)
    b: datetime = datetime(2020, 6, 15, 12, 0, 0, 0)
    c: datetime = datetime(2020, 6, 16, 0, 0, 0, 0)
    assert a == b
    assert a < c
    assert c > a
    assert a <= b and a >= b
    assert a != c


def test_datetime_isoformat_round_trip() -> None:
    dt: datetime = datetime(2020, 6, 15, 12, 30, 45)
    assert dt.isoformat() == "2020-06-15T12:30:45"
    assert str(dt) == "2020-06-15 12:30:45"
    withus: datetime = datetime(2020, 6, 15, 12, 30, 45, 7000)
    assert withus.isoformat() == "2020-06-15T12:30:45.007000"
    assert datetime.fromisoformat("2020-06-15T12:30:45.007000") == withus
    assert datetime.fromisoformat("2020-06-15 12:30:45") == dt
    assert datetime.fromisoformat("2020-06-15") == datetime(2020, 6, 15)
    assert datetime.fromisoformat("2020-06-15T12:30:45.123") == \
        datetime(2020, 6, 15, 12, 30, 45, 123000)


def test_datetime_replace() -> None:
    dt: datetime = datetime(2020, 6, 15, 12, 30, 45, 500000)
    assert dt.replace(year=2021) == datetime(2021, 6, 15, 12, 30, 45, 500000)
    assert dt.replace(hour=0, minute=0, second=0, microsecond=0) == \
        datetime(2020, 6, 15, 0, 0, 0, 0)


def test_datetime_combine_and_fromordinal() -> None:
    d: date = date(2020, 6, 15)
    assert datetime.combine(d, 12, 30) == datetime(2020, 6, 15, 12, 30, 0, 0)
    assert datetime.fromordinal(d.toordinal()) == datetime(2020, 6, 15)


def test_datetime_utc_from_timestamp() -> None:
    # Cross-checked against the `time` module (itself oracle-differential):
    # the Unix epoch is 1970-01-01 00:00:00 UTC, a Thursday.
    ep: datetime = datetime.utcfromtimestamp(0.0)
    assert ep.year == 1970 and ep.month == 1 and ep.day == 1
    assert ep.hour == 0 and ep.minute == 0 and ep.second == 0
    assert ep.weekday() == 3
    two_days: datetime = datetime.utcfromtimestamp(172800.0)
    assert two_days.day == 3
    frac: datetime = datetime.utcfromtimestamp(1.5)
    assert frac.microsecond == 500000


def test_datetime_now_sane() -> None:
    now: datetime = datetime.now()
    st: time.struct_time = time.localtime(None)
    assert now.year == st.tm_year
    assert now.year >= 2024
    assert now.month >= 1 and now.month <= 12
    assert now.day >= 1 and now.day <= 31
    delta: timedelta = now - datetime._from_struct(st, 0)
    assert _abs_i(delta.total_microseconds()) < 2_000_000


def test_datetime_timestamp_round_trip() -> None:
    # timestamp() interprets naive as local; fromtimestamp() inverts it.
    dt: datetime = datetime(2020, 6, 1, 12, 30, 45, 250000)
    ts: float = dt.timestamp()
    back: datetime = datetime.fromtimestamp(ts)
    gap: timedelta = back - dt
    assert _abs_i(gap.total_microseconds()) <= 1


def test_module_constants() -> None:
    assert MINYEAR == 1
    assert MAXYEAR == 9999


def __main__() -> int:
    test_ordinal_anchors()
    test_weekday_anchors()
    test_ymd_round_trip()
    test_bad_fields_raise()
    test_timedelta_components()
    test_timedelta_str()
    test_timedelta_arithmetic()
    test_timedelta_div_mod()
    test_timedelta_compare_and_bool()
    test_timedelta_hashable()
    test_date_arithmetic()
    test_date_iso_and_replace()
    test_datetime_components()
    test_datetime_min_max()
    test_datetime_arithmetic()
    test_datetime_compare()
    test_datetime_isoformat_round_trip()
    test_datetime_replace()
    test_datetime_combine_and_fromordinal()
    test_datetime_utc_from_timestamp()
    test_datetime_now_sane()
    test_datetime_timestamp_round_trip()
    test_module_constants()
    print("datetime_wave7 ok")
    return 0
