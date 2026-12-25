# natpy-test: kind=case expect=run
# summary: datetime -- the clock, timestamps before 1970 and those that round to the next second, the last days of long
#   cycles, ordering, ordinals and ISO text that is refused, and timedelta division both ways
# exercises: 05-stdlib/modules.md's `datetime` row

from __future__ import annotations
import time
from datetime import date, datetime, timedelta
from typing import Callable
from test_registry import ITestRegistry


def _error(run: Callable[[], object | None]) -> str:
    try:
        run()
    except ValueError as e:
        return "ValueError: " + str(e)
    except OverflowError as e:
        return "OverflowError"
    return "nothing"


def test_clock() -> None:
    before: float = time.time()
    now: datetime = datetime.now()
    assert before - 1.0 < now.timestamp() < time.time() + 1.0
    assert abs((datetime.today() - now).total_seconds()) < 60.0
    assert abs(date.today().toordinal() - now.toordinal()) <= 1
    assert date.fromtimestamp(before).toordinal() - now.toordinal() in (-1, 0, 1)


def test_timestamps() -> None:
    zone: float = datetime(1970, 1, 2).timestamp() - 86400.0
    for t in (0.0, 86400.25, 1.9999999, 0.9999996, 1000000000.5, 86399.0000004, 86401.9999994):
        when: datetime = datetime.fromtimestamp(zone + t)
        print(t, (when - datetime(1970, 1, 1)).total_seconds())


def test_calendar_cycles() -> None:
    for text in ("2000-12-31", "2100-12-31", "2096-12-31", "2099-12-31", "2001-01-01", "0400-12-31", "2004-02-29", "2100-03-01"):
        d: date = date.fromisoformat(text)
        assert date.fromordinal(d.toordinal()) == d and str(d) == text
        assert (d + timedelta(days=1)).toordinal() == d.toordinal() + 1
    assert _error(lambda: date(1900, 2, 29)).startswith("ValueError: day 29 must be in range 1..28")
    assert date(2000, 2, 29).isoweekday() == 2 and datetime(2000, 2, 29).isoweekday() == 2


def test_ordering() -> None:
    a: date = date(2020, 1, 1)
    b: date = date(2020, 1, 2)
    assert a < b and a <= b and b > a and b >= a and not a > b and not a >= b and not b < a and not b <= a
    x: timedelta = timedelta(1)
    y: timedelta = timedelta(2)
    assert x < y and x <= y and y > x and y >= x and not x > y and not y <= x
    assert len({a, date(2020, 1, 1), b}) == 2 and len({x, timedelta(1), y}) == 2
    assert len({datetime(2020, 1, 1), datetime(2020, 1, 1)}) == 1


def test_refused_values() -> None:
    for text in ("2020x01-01", "2020-01x01", "2020-1-1", "2020-01-0a", "20201", "2020-01-0\u0661", "20200101"):
        print(ascii(text), _error(_iso_date(text)))
    for text in ("2020-01-01T1", "2020-01-01T10x20", "2020-01-01T10:2", "2020-01-01T10:20x30", "2020-01-01T10:20:3",
                 "2020-01-01T10:20:30x5", "2020-01-01T10:20:30.", "2020-01-01", "2020-01-01T10", "2020-01-01T10:20:30.5"):
        print(text, _error(_iso_datetime(text)))
    assert _error(lambda: date.fromordinal(0)).startswith("ValueError") and _error(lambda: date.fromordinal(9999999)).startswith("ValueError")
    assert _error(lambda: datetime.fromordinal(0)).startswith("ValueError")
    assert _error(lambda: datetime.fromordinal(9999999)).startswith("ValueError")
    assert _error(lambda: date(10000, 1, 1)).startswith("ValueError: year") and _error(lambda: date(0, 1, 1)).startswith("ValueError: year")
    assert _error(lambda: datetime(2020, 1, 1, -1)).startswith("ValueError: hour")
    assert _error(lambda: date(1, 1, 1) - timedelta(1)) == "OverflowError"


def _iso_date(text: str) -> Callable[[], object | None]:
    return lambda: str(date.fromisoformat(text))


def _iso_datetime(text: str) -> Callable[[], object | None]:
    return lambda: str(datetime.fromisoformat(text))


def test_text_and_replace() -> None:
    d: date = date(2024, 3, 9)
    t: datetime = datetime(2024, 3, 9, 7, 5, 1)
    assert d.ctime() == "Sat Mar  9 00:00:00 2024" and t.ctime() == "Sat Mar  9 07:05:01 2024"
    assert d.strftime("100%% %d%") == "100% 09%" and f"{d}" == "2024-03-09"
    assert t.replace(month=4) == datetime(2024, 4, 9, 7, 5, 1) and t.replace(day=10).day == 10 and t.replace(year=2023).month == 3


def test_division_rounds_to_even() -> None:
    for us in (1, 3, 5, 7, -1, -3, -5):
        for by in (2, -2, 3, -3, 4):
            print(us, by, repr(timedelta(microseconds=us) / by))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_clock, test_clock.__name__)
    registry.add_test_method(test_timestamps, test_timestamps.__name__)
    registry.add_test_method(test_calendar_cycles, test_calendar_cycles.__name__)
    registry.add_test_method(test_ordering, test_ordering.__name__)
    registry.add_test_method(test_refused_values, test_refused_values.__name__)
    registry.add_test_method(test_text_and_replace, test_text_and_replace.__name__)
    registry.add_test_method(test_division_rounds_to_even, test_division_rounds_to_even.__name__)
