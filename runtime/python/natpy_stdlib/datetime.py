# Portions derived from CPython 3.14 (Lib/_pydatetime.py), Copyright (c) 2001 Python Software Foundation;
# All Rights Reserved. Used under the PSF License Agreement Version 2: see NOTICE.
"""datetime -- naive proleptic-Gregorian date/time value types.

Three flat ``@value_type`` structs over a single 64-bit integer each -- no
heap allocation, no refcount, no vtable (the real-game ``engine/timedelta.py``
model, which in turn is .NET's ``DateTime`` tick scheme):

* ``timedelta`` -- ``us``: a signed microsecond count.
* ``date``     -- ``ordinal``: proleptic Gregorian day number, ``0001-01-01 == 1``
  (identical to CPython's ``date.toordinal()``).
* ``datetime`` -- ``us``: microseconds since ``0001-01-01 00:00:00``.

Calendar arithmetic (``_ymd2ord`` / ``_ord2ymd`` / leap-year rules) is ported
verbatim from CPython 3.14's ``Lib/_pydatetime.py``, so the year/month/day
breakdown is bit-identical to CPython for every representable instant.

Deliberate deviations from CPython's ``datetime`` (forced by NatPy's static /
value-type model, or by scope):

1. **Naive only.** No ``tzinfo`` / ``timezone`` / ``datetime.time`` class /
   ``fold``; no ``utcoffset`` / ``dst`` / ``tzname`` / ``astimezone``.
   ``now`` / ``utcnow`` / ``timestamp`` / ``fromtimestamp`` interpret naive
   values as *local* time exactly as CPython's naive path does.
2. **Field accessors that CPython exposes as attributes are ``@property``**
   -- ``d.year`` / ``d.month`` / ``d.day``, ``dt.year`` .. ``dt.microsecond``,
   ``td.days`` / ``td.seconds`` / ``td.microseconds`` (no call), matching
   CPython exactly. ``@property`` getters on a ``@value_type`` are supported
   (value-vs-reference.md §7). CPython's real *methods* stay methods
   (``d.weekday()``, ``td.total_seconds()``, ...). The static
   descriptor form (``date.year.fget(d)``) is not available on a value type
   -- read the property on an instance.
3. **The public constructors are CPython's real ones.** ``@dataclass(
   frozen=True, init=False)`` + a hand-written ``def __init__`` (value-vs-
   reference.md §2a) gives each flat value type CPython's actual calendar-
   component constructor: ``date(year, month, day)``,
   ``datetime(year, month, day, hour=0, minute=0, second=0, microsecond=0)``,
   ``timedelta(days=0.0, seconds=0.0, microseconds=0.0, milliseconds=0.0,
   minutes=0.0, hours=0.0, weeks=0.0)``. The single storage field
   (``us`` / ``ordinal``) is no longer reachable through the type call;
   internal raw-integer construction is the module-private ``_td`` / ``_dt``
   / ``_mk_date`` helpers (each a one-line bridge to a raw C++ static
   factory ``_raw`` on the struct -- an unambiguous static member, not a
   second ctor overload).
4. **``min`` / ``max`` / ``resolution`` are ``@classmethod``s**
   (``datetime.max()``), not class attributes -- a ``@value_type`` cannot
   carry an instance of itself as a class-level constant.
5. **``timedelta`` spans a signed 64-bit microsecond count**
   (~+/-106 million days, 292471 years), narrower than CPython's
   ``+/-999999999`` days; past it every operation raises ``OverflowError``.
   ``timedelta.__init__`` accumulates its float components in ``float`` and
   rounds once to microseconds, so an extreme mix of huge float components can
   differ by 1 us from CPython's exact per-component integer carry.
6. **``timedelta * float`` / ``timedelta / float`` round in ``float``.**
   CPython scales through ``float.as_integer_ratio()`` in exact integer
   arithmetic; NatPy multiplies/divides the microsecond count in ``float``
   and rounds once (half to even), which agrees with CPython whenever the
   product is exactly representable (every count below 2**53 us, ~285
   years, times a float of modest precision). The polymorphic operators
   themselves are CPython's, as ``@overload``-declared dunders
   (functions-and-calls.md §11): ``td / td -> float``, ``td / int|float``,
   ``td // td -> int``, ``td // int``, ``td % td``, ``divmod(td, td)``,
   ``int|float * td``, ``date - date|timedelta``, ``datetime -
   datetime|timedelta`` and ``timedelta + date|datetime``.
7. **``strftime`` delegates to ``time.strftime``** over ``timetuple()`` --
   the ``time`` module's supported directive set, plus ``%f``;
   ``f"{d:%Y}"`` formats through it.
8. **``fromisoformat`` accepts the canonical fixed-width forms only**:
   ``YYYY-MM-DD`` (or ``YYYYMMDD`` alone) optionally followed by any
   separator and ``HH[:MM[:SS[.ffffff]]]``. No timezone offset, no
   week-date, no other of CPython 3.11+'s relaxed spellings.
9. The single storage field (``timedelta.us`` / ``date.ordinal`` /
   ``datetime.us``) is Python-visible; CPython exposes no such attribute.
   Reading it is harmless; there is nothing to write (frozen).
10. ``datetime.to_date()`` is CPython's ``datetime.date()`` -- renamed
    because a method named ``date`` shadows the ``date`` type in its own
    C++ return-type position.

"""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import overload
from natpy import __emit_cpp__, __noexcept__, value_type

MINYEAR: int = 1
MAXYEAR: int = 9999

_US_PER_SECOND: int = 1_000_000
_US_PER_DAY: int = 86_400 * 1_000_000
_MAXORDINAL: int = 3_652_059  # date.max.toordinal()

_DAYS_IN_MONTH: list[int] = [-1, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
_DAYS_BEFORE_MONTH: list[int] = [-1, 0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]

_DI400Y: int = 146_097  # days in 400 years
_DI100Y: int = 36_524   # days in 100 years
_DI4Y: int = 1_461      # days in 4 years


# --- calendar core (ported from CPython Lib/_pydatetime.py) ---------------

def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _days_before_year(year: int) -> int:
    y: int = year - 1
    return y * 365 + y // 4 - y // 100 + y // 400


def _divide_and_round(a: int, b: int) -> int:
    """``a / b`` rounded to the nearest integer, ties to even (ported from
    CPython's ``Lib/_pydatetime.py``; ``timedelta / int``)."""
    q, r = divmod(a, b)
    r *= 2
    greater_than_half: bool = r > b if b > 0 else r < b
    if greater_than_half or (r == b and q % 2 == 1):
        q += 1
    return q


def _days_in_month(year: int, month: int) -> int:
    if month == 2 and _is_leap(year):
        return 29
    return _DAYS_IN_MONTH[month]


def _days_before_month(year: int, month: int) -> int:
    extra: int = 1 if (month > 2 and _is_leap(year)) else 0
    return _DAYS_BEFORE_MONTH[month] + extra


def _ymd2ord(year: int, month: int, day: int) -> int:
    return _days_before_year(year) + _days_before_month(year, month) + day


def _ord2ymd(n: int) -> tuple[int, int, int]:
    """ordinal -> (year, month, day), 0001-01-01 == 1."""
    n = n - 1
    n400: int = n // _DI400Y
    n = n % _DI400Y
    year: int = n400 * 400 + 1

    n100: int = n // _DI100Y
    n = n % _DI100Y

    n4: int = n // _DI4Y
    n = n % _DI4Y

    n1: int = n // 365
    n = n % 365

    year = year + n100 * 100 + n4 * 4 + n1
    if n1 == 4 or n100 == 4:
        return year - 1, 12, 31

    leap: bool = n1 == 3 and (n4 != 24 or n100 == 3)
    month: int = (n + 50) >> 5
    leap_extra: int = 1 if (month > 2 and leap) else 0
    preceding: int = _DAYS_BEFORE_MONTH[month] + leap_extra
    if preceding > n:
        month = month - 1
        feb_extra: int = 1 if (month == 2 and leap) else 0
        preceding = preceding - (_DAYS_IN_MONTH[month] + feb_extra)
    n = n - preceding
    return year, month, n + 1


def _check_date_fields(year: int, month: int, day: int) -> None:
    if year < MINYEAR or year > MAXYEAR:
        raise ValueError(f"year must be in 1..9999, not {year}")
    if month < 1 or month > 12:
        raise ValueError(f"month must be in 1..12, not {month}")
    dim: int = _days_in_month(year, month)
    if day < 1 or day > dim:
        raise ValueError(f"day {day} must be in range 1..{dim} for month {month} in year {year}")


def _check_time_fields(hour: int, minute: int, second: int, microsecond: int) -> None:
    if hour < 0 or hour > 23:
        raise ValueError(f"hour must be in 0..23, not {hour}")
    if minute < 0 or minute > 59:
        raise ValueError(f"minute must be in 0..59, not {minute}")
    if second < 0 or second > 59:
        raise ValueError(f"second must be in 0..59, not {second}")
    if microsecond < 0 or microsecond > 999_999:
        raise ValueError(f"microsecond must be in 0..999999, not {microsecond}")


def _pad(n: int, width: int) -> str:
    return str(n).zfill(width)


def _checked_us(us: float) -> int:
    """A ``timedelta``'s microsecond count, when a 64-bit one holds it."""
    if abs(us) >= 9.2233720368547e18:
        days: float = us / _US_PER_DAY
        if abs(days) >= 2147483648.0:
            raise OverflowError("Python int too large to convert to C int")
        raise OverflowError(f"days={int(days)}; must have magnitude <= 999999999")
    return round(us)


def _checked_ordinal(ordinal: int) -> int:
    if ordinal < 1 or ordinal > _MAXORDINAL:
        raise OverflowError("date value out of range")
    return ordinal


def _checked_instant(us: int) -> int:
    if us < 0 or us >= _MAXORDINAL * _US_PER_DAY:
        raise OverflowError("date value out of range")
    return us


def _expand_format(fmt: str, us: int) -> str:
    """``strftime``'s directives that ``time.strftime`` lacks: ``%f``, and the empty ``%z``/``%Z`` of a naive value."""
    out: list[str] = []
    n: int = len(fmt)
    i: int = 0
    while i < n:
        c: str = fmt[i]
        if c != "%" or i + 1 == n:
            out.append(c)
            i += 1
            continue
        code: str = fmt[i + 1]
        i += 2
        if code == "f":
            out.append(_pad(us, 6))
        elif code != "z" and code != "Z":
            out.append(c + code)
    return "".join(out)


def _iso_number(s: str, text: str) -> int:
    """The digits ``text`` of the ISO string ``s``."""
    if not (text.isascii() and text.isdigit()):
        raise ValueError(f"Invalid isoformat string: {s!r}")
    return int(text)


def _iso_date(s: str, text: str) -> tuple[int, int, int]:
    """The date ``text`` of the ISO string ``s``: ``YYYY-MM-DD`` or ``YYYYMMDD``."""
    if len(text) == 8:
        return _iso_number(s, text[0:4]), _iso_number(s, text[4:6]), _iso_number(s, text[6:8])
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise ValueError(f"Invalid isoformat string: {s!r}")
    return _iso_number(s, text[0:4]), _iso_number(s, text[5:7]), _iso_number(s, text[8:10])


# --- timedelta ----------------------------------------------------------

@dataclass(frozen=True, init=False)
@value_type
class timedelta:
    us: int

    # `@dataclass(init=False)` (value-vs-reference.md §2a) lets this flat
    # value type carry CPython's real 7-argument constructor signature
    # instead of the raw one-field tick ctor. The single stored field is
    # still `us` (a signed microsecond count); the ctor accumulates its
    # float components exactly as CPython's does. The internal integer
    # construction path the arithmetic dunders need is the raw C++ static
    # factory `_raw` below (an unambiguous static member, not a second
    # constructor overload) reached from NatPy via the module-private
    # `_td(us)` helper.
    __emit_cpp__("public: static timedelta _raw(int64_t v) noexcept { timedelta t; t.us = v; return t; }")
    # ^ `timedelta t;` resolves to the 7-parameter ctor above with every
    #   argument defaulted -- no separate default ctor is added here (it
    #   would be ambiguous with the all-defaulted 7-float ctor).

    def __init__(self, days: float = 0.0, seconds: float = 0.0, microseconds: float = 0.0,
                 milliseconds: float = 0.0, minutes: float = 0.0, hours: float = 0.0,
                 weeks: float = 0.0) -> None:
        total: float = 0.0
        total = total + weeks * (7.0 * 86_400.0 * 1e6)
        total = total + days * (86_400.0 * 1e6)
        total = total + hours * (3_600.0 * 1e6)
        total = total + minutes * (60.0 * 1e6)
        total = total + seconds * 1e6
        total = total + milliseconds * 1_000.0
        total = total + microseconds
        self.us = _checked_us(total)

    @classmethod
    def min(cls) -> timedelta:
        return _td(-0x7FFFFFFFFFFFFFFF - 1)

    @classmethod
    def max(cls) -> timedelta:
        return _td(0x7FFFFFFFFFFFFFFF)

    @classmethod
    def resolution(cls) -> timedelta:
        return _td(1)

    # normalized components, sign carried by `days` (CPython semantics) --
    # NatPy `//` and `%` already floor, so no truncation fixup is needed.
    # These are CPython attributes, so `@property` (value-vs-reference.md §7):
    # `td.days` (no call).
    @property
    def days(self) -> int:
        return self.us // _US_PER_DAY

    @property
    def seconds(self) -> int:
        return (self.us % _US_PER_DAY) // _US_PER_SECOND

    @property
    def microseconds(self) -> int:
        return self.us % _US_PER_SECOND

    def total_seconds(self) -> float:
        return self.us / 1e6

    def total_microseconds(self) -> int:
        return self.us

    def __add__(self, other: timedelta) -> timedelta:
        _checked_us(float(self.us) + float(other.us))
        return _td(self.us + other.us)

    def __sub__(self, other: timedelta) -> timedelta:
        _checked_us(float(self.us) - float(other.us))
        return _td(self.us - other.us)

    def __neg__(self) -> timedelta:
        return _td(-self.us)

    def __pos__(self) -> timedelta:
        return _td(self.us)

    def __abs__(self) -> timedelta:
        return _td(-self.us) if self.us < 0 else _td(self.us)

    @overload
    def __mul__(self, other: int) -> timedelta: ...
    @overload
    def __mul__(self, other: float) -> timedelta: ...
    def __mul__(self, other: int | float) -> timedelta:
        if isinstance(other, int):
            _checked_us(float(self.us) * float(other))
            return _td(self.us * other)
        return _td(_checked_us(self.us * other))

    @overload
    def __rmul__(self, other: int) -> timedelta: ...
    @overload
    def __rmul__(self, other: float) -> timedelta: ...
    def __rmul__(self, other: int | float) -> timedelta:
        return self * other

    @overload
    def __truediv__(self, other: timedelta) -> float: ...
    @overload
    def __truediv__(self, other: int) -> timedelta: ...
    @overload
    def __truediv__(self, other: float) -> timedelta: ...
    def __truediv__(self, other: timedelta | int | float) -> float | timedelta:
        if isinstance(other, timedelta):
            return self.us / other.us
        if isinstance(other, int):
            return _td(_divide_and_round(self.us, other))
        return _td(_checked_us(self.us / other))

    @overload
    def __floordiv__(self, other: timedelta) -> int: ...
    @overload
    def __floordiv__(self, other: int) -> timedelta: ...
    def __floordiv__(self, other: timedelta | int) -> int | timedelta:
        if isinstance(other, timedelta):
            return self.us // other.us
        return _td(self.us // other)

    def __mod__(self, other: timedelta) -> timedelta:
        return _td(self.us % other.us)

    def __divmod__(self, other: timedelta) -> tuple[int, timedelta]:
        q, r = divmod(self.us, other.us)
        return q, _td(r)

    def __bool__(self) -> bool:
        return self.us != 0

    def __eq__(self, other: timedelta) -> bool:
        return self.us == other.us

    def __lt__(self, other: timedelta) -> bool:
        return self.us < other.us

    def __le__(self, other: timedelta) -> bool:
        return self.us <= other.us

    def __gt__(self, other: timedelta) -> bool:
        return self.us > other.us

    def __ge__(self, other: timedelta) -> bool:
        return self.us >= other.us

    def __hash__(self) -> int:
        return self.us

    def __str__(self) -> str:
        d: int = self.days
        s: int = self.seconds
        micro: int = self.microseconds
        hh: int = s // 3600
        mm: int = (s % 3600) // 60
        ss: int = s % 60
        out: str = str(hh) + ":" + _pad(mm, 2) + ":" + _pad(ss, 2)
        if d != 0:
            plural: str = "" if (d == 1 or d == -1) else "s"
            out = str(d) + " day" + plural + ", " + out
        if micro != 0:
            out = out + "." + _pad(micro, 6)
        return out

    def __repr__(self) -> str:
        parts: list[str] = []
        if self.days != 0:
            parts.append(f"days={self.days}")
        if self.seconds != 0:
            parts.append(f"seconds={self.seconds}")
        if self.microseconds != 0:
            parts.append(f"microseconds={self.microseconds}")
        return "datetime.timedelta(" + (", ".join(parts) if parts else "0") + ")"


@__noexcept__
def _td(us: int) -> timedelta:
    """Internal integer construction path (bypasses the public 7-float
    ``__init__``): builds a ``timedelta`` directly from a raw microsecond
    count via the raw C++ static factory."""
    return __emit_cpp__[timedelta]("timedelta::_raw(us)")


# --- date -------------------------------------------------------------

@dataclass(frozen=True, init=False)
@value_type
class date:
    ordinal: int

    # value-vs-reference.md §2a: CPython's real ``date(year, month, day)``
    # constructor. The single stored field is still ``ordinal`` (a proleptic
    # Gregorian day number); ``__init__`` validates the calendar fields and
    # computes it. Internal ordinal construction goes through ``_mk_date``
    # -> the raw C++ static factory ``_raw``.
    __emit_cpp__("""
    public: date() noexcept { this->ordinal = 0; }
    public: static date _raw(int64_t v) noexcept { date d; d.ordinal = v; return d; }
    """)

    def __init__(self, year: int, month: int, day: int) -> None:
        _check_date_fields(year, month, day)
        self.ordinal = _ymd2ord(year, month, day)

    @classmethod
    def today(cls) -> date:
        st: time.struct_time = time.localtime(None)
        return _mk_date(_ymd2ord(st.tm_year, st.tm_mon, st.tm_mday))

    @classmethod
    def fromordinal(cls, n: int) -> date:
        if n < 1 or n > _MAXORDINAL:
            raise ValueError("ordinal must be >= 1" if n < 1 else "ordinal is out of range")
        return _mk_date(n)

    @classmethod
    def fromisoformat(cls, s: str) -> date:
        y, m, d = _iso_date(s, s)
        return date(y, m, d)

    @classmethod
    def fromtimestamp(cls, t: float) -> date:
        st: time.struct_time = time.localtime(t)
        return _mk_date(_ymd2ord(st.tm_year, st.tm_mon, st.tm_mday))

    @classmethod
    def min(cls) -> date:
        return _mk_date(1)

    @classmethod
    def max(cls) -> date:
        return _mk_date(_MAXORDINAL)

    @classmethod
    def resolution(cls) -> timedelta:
        return _td(_US_PER_DAY)

    # CPython attributes -> `@property` (value-vs-reference.md §7): `d.year`.
    @property
    def year(self) -> int:
        y, m, d = _ord2ymd(self.ordinal)
        return y

    @property
    def month(self) -> int:
        y, m, d = _ord2ymd(self.ordinal)
        return m

    @property
    def day(self) -> int:
        y, m, d = _ord2ymd(self.ordinal)
        return d

    def toordinal(self) -> int:
        return self.ordinal

    def weekday(self) -> int:
        return (self.ordinal + 6) % 7

    def isoweekday(self) -> int:
        return self.weekday() + 1

    def timetuple(self) -> time.struct_time:
        y, m, d = _ord2ymd(self.ordinal)
        yday: int = _days_before_month(y, m) + d
        return time.struct_time(y, m, d, 0, 0, 0, self.weekday(), yday, -1)

    def isoformat(self) -> str:
        y, m, d = _ord2ymd(self.ordinal)
        return _pad(y, 4) + "-" + _pad(m, 2) + "-" + _pad(d, 2)

    def strftime(self, fmt: str) -> str:
        return time.strftime(_expand_format(fmt, 0), self.timetuple())

    def __format__(self, fmt: str) -> str:
        return self.strftime(fmt) if fmt else self.isoformat()

    def ctime(self) -> str:
        return time.asctime(self.timetuple())

    def replace(self, year: int = -1, month: int = -1, day: int = -1) -> date:
        y, m, d = _ord2ymd(self.ordinal)
        ny: int = y if year == -1 else year
        nm: int = m if month == -1 else month
        nd: int = d if day == -1 else day
        return date(ny, nm, nd)

    def __add__(self, other: timedelta) -> date:
        return _mk_date(_checked_ordinal(self.ordinal + other.days))

    def __radd__(self, other: timedelta) -> date:
        return self + other

    @overload
    def __sub__(self, other: date) -> timedelta: ...
    @overload
    def __sub__(self, other: timedelta) -> date: ...
    def __sub__(self, other: date | timedelta) -> timedelta | date:
        if isinstance(other, timedelta):
            return _mk_date(_checked_ordinal(self.ordinal - other.days))
        return _td((self.ordinal - other.ordinal) * _US_PER_DAY)

    def __eq__(self, other: date) -> bool:
        return self.ordinal == other.ordinal

    def __lt__(self, other: date) -> bool:
        return self.ordinal < other.ordinal

    def __le__(self, other: date) -> bool:
        return self.ordinal <= other.ordinal

    def __gt__(self, other: date) -> bool:
        return self.ordinal > other.ordinal

    def __ge__(self, other: date) -> bool:
        return self.ordinal >= other.ordinal

    def __hash__(self) -> int:
        return self.ordinal

    def __str__(self) -> str:
        return self.isoformat()

    def __repr__(self) -> str:
        y, m, d = _ord2ymd(self.ordinal)
        return f"datetime.date({y}, {m}, {d})"


@__noexcept__
def _mk_date(ordinal: int) -> date:
    """Internal ordinal construction path (bypasses the public
    ``date(year, month, day)`` ctor)."""
    return __emit_cpp__[date]("date::_raw(ordinal)")


# --- datetime -------------------------------------------------------------

@dataclass(frozen=True, init=False)
@value_type
class datetime:
    us: int

    # value-vs-reference.md §2a: CPython's real
    # ``datetime(year, month, day, hour=0, minute=0, second=0,
    # microsecond=0)`` constructor. The single stored field is still ``us``
    # (microseconds since 0001-01-01 00:00:00); ``__init__`` validates the
    # calendar/clock fields and computes it. Internal microsecond
    # construction goes through ``_dt`` -> the raw C++ static factory
    # ``_raw``.
    __emit_cpp__("""
    public: datetime() noexcept { this->us = 0; }
    public: static datetime _raw(int64_t v) noexcept { datetime x; x.us = v; return x; }
    """)

    def __init__(self, year: int, month: int, day: int, hour: int = 0, minute: int = 0,
                 second: int = 0, microsecond: int = 0) -> None:
        _check_date_fields(year, month, day)
        _check_time_fields(hour, minute, second, microsecond)
        day_us: int = (_ymd2ord(year, month, day) - 1) * _US_PER_DAY
        time_us: int = ((hour * 3600 + minute * 60 + second) * _US_PER_SECOND
                        + microsecond)
        self.us = day_us + time_us

    @classmethod
    def combine(cls, d: date, hour: int = 0, minute: int = 0, second: int = 0,
                microsecond: int = 0) -> datetime:
        _check_time_fields(hour, minute, second, microsecond)
        time_us: int = ((hour * 3600 + minute * 60 + second) * _US_PER_SECOND
                        + microsecond)
        return _dt((d.ordinal - 1) * _US_PER_DAY + time_us)

    @classmethod
    def _from_struct(cls, st: time.struct_time, frac_us: int) -> datetime:
        day_us: int = (_ymd2ord(st.tm_year, st.tm_mon, st.tm_mday) - 1) * _US_PER_DAY
        time_us: int = ((st.tm_hour * 3600 + st.tm_min * 60 + st.tm_sec)
                        * _US_PER_SECOND + frac_us)
        return _dt(day_us + time_us)

    @classmethod
    def now(cls) -> datetime:
        t: float = time.time()
        whole: int = int(t)
        frac_us: int = round((t - whole) * 1e6)
        if frac_us >= _US_PER_SECOND:
            frac_us = _US_PER_SECOND - 1
        if frac_us < 0:
            frac_us = 0
        return datetime._from_struct(time.localtime(t), frac_us)

    @classmethod
    def utcnow(cls) -> datetime:
        """Deprecated in CPython 3.12+; kept as the naive-UTC snapshot.
        Prefer ``now()`` for local wall time."""
        t: float = time.time()
        whole: int = int(t)
        frac_us: int = round((t - whole) * 1e6)
        if frac_us >= _US_PER_SECOND:
            frac_us = _US_PER_SECOND - 1
        if frac_us < 0:
            frac_us = 0
        return datetime._from_struct(time.gmtime(t), frac_us)

    @classmethod
    def today(cls) -> datetime:
        return datetime.now()

    @classmethod
    def fromtimestamp(cls, t: float) -> datetime:
        whole: int = int(t)
        frac_us: int = round((t - whole) * 1e6)
        if frac_us >= _US_PER_SECOND:
            frac_us = _US_PER_SECOND - 1
        if frac_us < 0:
            frac_us = 0
        return datetime._from_struct(time.localtime(t), frac_us)

    @classmethod
    def utcfromtimestamp(cls, t: float) -> datetime:
        whole: int = int(t)
        frac_us: int = round((t - whole) * 1e6)
        if frac_us >= _US_PER_SECOND:
            frac_us = _US_PER_SECOND - 1
        if frac_us < 0:
            frac_us = 0
        return datetime._from_struct(time.gmtime(t), frac_us)

    @classmethod
    def fromordinal(cls, n: int) -> datetime:
        if n < 1 or n > _MAXORDINAL:
            raise ValueError("ordinal must be >= 1" if n < 1 else "ordinal is out of range")
        return _dt((n - 1) * _US_PER_DAY)

    @classmethod
    def fromisoformat(cls, s: str) -> datetime:
        y, m, d = _iso_date(s, s[0:10])
        rest: str = s[11:]
        n: int = len(rest)
        if len(s) <= 10:
            return datetime(y, m, d)
        # HH[:MM[:SS[.ffffff]]]
        if n < 2 or (n > 2 and (n < 5 or rest[2] != ":")) or (n > 5 and (n < 8 or rest[5] != ":")):
            raise ValueError(f"Invalid isoformat string: {s!r}")
        frac: str = rest[9:]
        if n > 8 and (rest[8] != "." or not frac):
            raise ValueError(f"Invalid isoformat string: {s!r}")
        hour: int = _iso_number(s, rest[0:2])
        minute: int = _iso_number(s, rest[3:5]) if n > 2 else 0
        second: int = _iso_number(s, rest[6:8]) if n > 5 else 0
        microsecond: int = _iso_number(s, frac[0:6].ljust(6, "0")) if frac else 0
        return datetime(y, m, d, hour, minute, second, microsecond)

    @classmethod
    def min(cls) -> datetime:
        return _dt(0)

    @classmethod
    def max(cls) -> datetime:
        return datetime(9999, 12, 31, 23, 59, 59, 999_999)

    @classmethod
    def resolution(cls) -> timedelta:
        return _td(1)

    def _ord(self) -> int:
        return self.us // _US_PER_DAY + 1

    def _day_us(self) -> int:
        return self.us % _US_PER_DAY

    # CPython attributes -> `@property` (value-vs-reference.md §7):
    # `dt.year`, `dt.hour`, ... (no call).
    @property
    def year(self) -> int:
        y, m, d = _ord2ymd(self._ord())
        return y

    @property
    def month(self) -> int:
        y, m, d = _ord2ymd(self._ord())
        return m

    @property
    def day(self) -> int:
        y, m, d = _ord2ymd(self._ord())
        return d

    @property
    def hour(self) -> int:
        return self._day_us() // (3600 * _US_PER_SECOND)

    @property
    def minute(self) -> int:
        return (self._day_us() // (60 * _US_PER_SECOND)) % 60

    @property
    def second(self) -> int:
        return (self._day_us() // _US_PER_SECOND) % 60

    @property
    def microsecond(self) -> int:
        return self._day_us() % _US_PER_SECOND

    def toordinal(self) -> int:
        return self._ord()

    def weekday(self) -> int:
        return (self._ord() + 6) % 7

    def isoweekday(self) -> int:
        return self.weekday() + 1

    def to_date(self) -> date:
        # Named ``to_date``, not CPython's ``date``: a method named ``date``
        # collides with the ``date`` type in this compiler's C++ output (the
        # method name shadows the type in its own return-type position).
        return _mk_date(self._ord())

    def timetuple(self) -> time.struct_time:
        y, m, d = _ord2ymd(self._ord())
        yday: int = _days_before_month(y, m) + d
        return time.struct_time(y, m, d, self.hour, self.minute,
                                self.second, self.weekday(), yday, -1)

    def timestamp(self) -> float:
        base: float = time.mktime(self.timetuple())
        return base + self.microsecond / 1e6

    def isoformat(self, sep: str = "T") -> str:
        y, m, d = _ord2ymd(self._ord())
        out: str = (_pad(y, 4) + "-" + _pad(m, 2) + "-" + _pad(d, 2) + sep
                    + _pad(self.hour, 2) + ":" + _pad(self.minute, 2) + ":"
                    + _pad(self.second, 2))
        micro: int = self.microsecond
        if micro != 0:
            out = out + "." + _pad(micro, 6)
        return out

    def strftime(self, fmt: str) -> str:
        return time.strftime(_expand_format(fmt, self.microsecond), self.timetuple())

    def __format__(self, fmt: str) -> str:
        return self.strftime(fmt) if fmt else self.isoformat(" ")

    def ctime(self) -> str:
        return time.asctime(self.timetuple())

    def replace(self, year: int = -1, month: int = -1, day: int = -1,
                hour: int = -1, minute: int = -1, second: int = -1,
                microsecond: int = -1) -> datetime:
        y, m, d = _ord2ymd(self._ord())
        ny: int = y if year == -1 else year
        nm: int = m if month == -1 else month
        nd: int = d if day == -1 else day
        nh: int = self.hour if hour == -1 else hour
        nmi: int = self.minute if minute == -1 else minute
        ns: int = self.second if second == -1 else second
        nus: int = self.microsecond if microsecond == -1 else microsecond
        return datetime(ny, nm, nd, nh, nmi, ns, nus)

    def __add__(self, other: timedelta) -> datetime:
        return _dt(_checked_instant(self.us + other.us))

    def __radd__(self, other: timedelta) -> datetime:
        return self + other

    @overload
    def __sub__(self, other: datetime) -> timedelta: ...
    @overload
    def __sub__(self, other: timedelta) -> datetime: ...
    def __sub__(self, other: datetime | timedelta) -> timedelta | datetime:
        if isinstance(other, timedelta):
            return _dt(_checked_instant(self.us - other.us))
        return _td(self.us - other.us)

    def __eq__(self, other: datetime) -> bool:
        return self.us == other.us

    def __lt__(self, other: datetime) -> bool:
        return self.us < other.us

    def __le__(self, other: datetime) -> bool:
        return self.us <= other.us

    def __gt__(self, other: datetime) -> bool:
        return self.us > other.us

    def __ge__(self, other: datetime) -> bool:
        return self.us >= other.us

    def __hash__(self) -> int:
        return self.us

    def __str__(self) -> str:
        return self.isoformat(" ")

    def __repr__(self) -> str:
        y, m, d = _ord2ymd(self._ord())
        out: str = f"datetime.datetime({y}, {m}, {d}, {self.hour}, {self.minute}"
        if self.second != 0 or self.microsecond != 0:
            out += f", {self.second}"
        if self.microsecond != 0:
            out += f", {self.microsecond}"
        return out + ")"


@__noexcept__
def _dt(us: int) -> datetime:
    """Internal microsecond construction path (bypasses the public
    ``datetime(year, month, day, ...)`` ctor)."""
    return __emit_cpp__[datetime]("datetime::_raw(us)")
