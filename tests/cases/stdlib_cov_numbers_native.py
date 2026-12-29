# natpy-test: kind=native-only expect=run
# summary: math over cython.float, math.round, the edges of a 64-bit int, and time and datetime where NatPy's own
#   shapes differ from CPython's (struct_time's constructor, utcnow)
# exercises: runtime/python/natpy_stdlib/math.py, runtime/python/natpy_stdlib/time.py, runtime/python/natpy_stdlib/datetime.py, 01-type-system/primitives.md

from __future__ import annotations
import math
import platform
import time
from datetime import datetime, timedelta
from typing import Callable

import cython


def _overflows(run: Callable[[], object | None]) -> bool:
    try:
        run()
    except OverflowError:
        return True
    return False


def _close(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6


def test_float32() -> None:
    x: cython.float = 0.5
    two: cython.float = 2.0
    assert _close(float(math.tan(x)), math.tan(0.5)) and _close(float(math.asin(x)), math.asin(0.5))
    assert _close(float(math.atan(x)), math.atan(0.5)) and _close(float(math.log(two, 4.0)), 0.5)
    assert _close(float(math.log2(two)), 1.0) and _close(float(math.log10(two)), math.log10(2.0))
    assert _close(float(math.exp2(x)), 2.0 ** 0.5) and _close(float(math.sinh(x)), math.sinh(0.5))
    assert _close(float(math.cosh(x)), math.cosh(0.5)) and _close(float(math.acosh(two)), math.acosh(2.0))
    assert _close(float(math.atanh(x)), math.atanh(0.5)) and _close(float(math.log1p(x)), math.log1p(0.5))
    assert _close(float(math.expm1(x)), math.expm1(0.5))
    wide: cython.double = 8.0
    assert _close(float(math.log(wide, 2.0)), 3.0) and _close(math.atan(0.5), 0.4636476090008061)


def test_64_bits() -> None:
    low: int = -0x7FFFFFFFFFFFFFFF - 1
    assert _overflows(lambda: math.gcd(low, 1)) and _overflows(lambda: math.prod([low, -1])) and _overflows(lambda: math.prod([low, 2]))
    assert _overflows(lambda: math.floor(9.3e18)) and _overflows(lambda: math.ceil(-9.3e18))
    assert _overflows(lambda: int.from_bytes(b"\xff" * 20, "big")) and _overflows(lambda: int.from_bytes(b"\x7f" + b"\xff" * 8, "big"))
    assert math.round(2.5) == 3.0 and math.round(2.345, 2) == 2.35 and math.round(-2.5) == -3.0 and math.round(7.4, 0) == 7.0


def _asctime_refused(month: int, weekday: int) -> bool:
    try:
        time.asctime(time.struct_time(2024, month, 1, 0, 0, 0, weekday, 1, 0))
    except ValueError:
        return True
    return False


def _utc_refused(t: float) -> bool:
    try:
        datetime.utcfromtimestamp(t)
    except ValueError:
        return True
    return False


def test_percent_at_the_end() -> None:
    """Windows's C library refuses the format; CPython has each platform's answer too."""
    text: str = ""
    try:
        text = datetime(2024, 3, 9).strftime("%d%")
    except ValueError as e:
        text = str(e)
    assert text == ("Invalid format string" if platform.system() == "Windows" else "09%")


def test_time() -> None:
    assert _utc_refused(-1e12) and _utc_refused(1e12) and str(datetime.utcfromtimestamp(-62135596800)) == "0001-01-01 00:00:00"
    assert _overflows(lambda: str(timedelta(days=200_000_000)))  # past 64 bits of microseconds
    assert _asctime_refused(0, 0) and _asctime_refused(13, 0) and _asctime_refused(1, -1) and not _asctime_refused(12, 6)
    for t in (-1.5, -0.0000004, -86400.25, 0.9999996):
        when: datetime = datetime.utcfromtimestamp(t)
        assert abs((when - datetime(1970, 1, 1)).total_seconds() - t) <= 1e-6
    assert str(datetime.utcfromtimestamp(-1.5)) == "1969-12-31 23:59:58.500000"
    assert abs((datetime.utcnow() - datetime.utcfromtimestamp(time.time())).total_seconds()) < 60.0


def __main__() -> int:
    test_float32()
    test_64_bits()
    test_percent_at_the_end()
    test_time()
    return 0
