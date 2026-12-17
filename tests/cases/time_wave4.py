# natpy-test: kind=case expect=run
# summary: time -- wall clock (time/time_ns > 0), monotonic non-decreasing,
#   perf_counter delta >= 0, sleep(0.0) returns, and the broken-down-time
#   calls pinned against the Unix epoch (gmtime(0) is 1970-01-01 Thu).
#   Oracle-differential: no wall-clock exact values are asserted; the
#   epoch-relative facts are identical under a real python3.
# exercises: 05-stdlib/modules.md's `time` row (landed early for Wave 4)

from __future__ import annotations
import time
from test_registry import ITestRegistry


def test_time_is_positive() -> None:
    assert time.time() > 0.0


def test_time_ns_is_positive() -> None:
    assert time.time_ns() > 0


def test_monotonic_is_non_decreasing() -> None:
    a: float = time.monotonic()
    b: float = time.monotonic()
    assert b >= a


def test_monotonic_ns_is_non_decreasing() -> None:
    a: int = time.monotonic_ns()
    b: int = time.monotonic_ns()
    assert b >= a


def test_perf_counter_delta_non_negative() -> None:
    a: float = time.perf_counter()
    b: float = time.perf_counter()
    assert b - a >= 0.0
    assert time.perf_counter_ns() >= 0


def test_sleep_zero_returns() -> None:
    time.sleep(0.0)
    assert True


def test_gmtime_epoch_fields() -> None:
    t: time.struct_time = time.gmtime(0.0)
    assert t.tm_year == 1970
    assert t.tm_mon == 1
    assert t.tm_mday == 1
    assert t.tm_hour == 0
    assert t.tm_min == 0
    assert t.tm_sec == 0
    assert t.tm_wday == 3   # 1970-01-01 was a Thursday; Monday==0
    assert t.tm_yday == 1


def test_strftime_epoch_round_trip() -> None:
    t: time.struct_time = time.gmtime(0.0)
    assert time.strftime("%Y-%m-%d", t) == "1970-01-01"
    assert time.strftime("%H:%M:%S", t) == "00:00:00"


def test_asctime_epoch() -> None:
    assert time.asctime(time.gmtime(0.0)) == "Thu Jan  1 00:00:00 1970"


def test_ctime_length() -> None:
    # ctime is local-time dependent, so only its fixed 24-char shape is
    # oracle-stable.
    assert len(time.ctime(0.0)) == 24


def test_mktime_localtime_round_trip() -> None:
    secs: float = 1000000.0
    back: float = time.mktime(time.localtime(secs))
    diff: float = back - secs
    if diff < 0.0:
        diff = -diff
    assert diff < 2.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_time_is_positive, test_time_is_positive.__name__)
    registry.add_test_method(test_time_ns_is_positive, test_time_ns_is_positive.__name__)
    registry.add_test_method(test_monotonic_is_non_decreasing, test_monotonic_is_non_decreasing.__name__)
    registry.add_test_method(test_monotonic_ns_is_non_decreasing, test_monotonic_ns_is_non_decreasing.__name__)
    registry.add_test_method(test_perf_counter_delta_non_negative, test_perf_counter_delta_non_negative.__name__)
    registry.add_test_method(test_sleep_zero_returns, test_sleep_zero_returns.__name__)
    registry.add_test_method(test_gmtime_epoch_fields, test_gmtime_epoch_fields.__name__)
    registry.add_test_method(test_strftime_epoch_round_trip, test_strftime_epoch_round_trip.__name__)
    registry.add_test_method(test_asctime_epoch, test_asctime_epoch.__name__)
    registry.add_test_method(test_ctime_length, test_ctime_length.__name__)
    registry.add_test_method(test_mktime_localtime_round_trip, test_mktime_localtime_round_trip.__name__)
