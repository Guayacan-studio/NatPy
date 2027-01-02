"""time -- clocks and broken-down time, over ``<chrono>`` / ``<ctime>``.

Implemented surface:

* ``time() -> float`` / ``time_ns() -> int`` -- wall clock, seconds /
  nanoseconds since the Unix epoch (``std::chrono::system_clock``).
* ``monotonic()`` / ``monotonic_ns()`` -- a clock that cannot go
  backwards (``std::chrono::steady_clock``). Its zero point is arbitrary;
  only differences are meaningful.
* ``perf_counter()`` / ``perf_counter_ns()`` -- highest-resolution
  monotonic clock. **Deviation:** identical to ``monotonic`` here
  (``steady_clock`` already is the highest-resolution steady clock);
  CPython uses a distinct source on some platforms.
* ``sleep(seconds: float) -> None`` -- ``std::this_thread::sleep_for``.
  A negative argument raises ``ValueError`` (matching CPython).
* ``struct_time`` -- a plain class with the nine ``tm_*`` int fields.
  **Deviations:** it is NOT a named tuple -- no ``t[0]`` indexing, no
  iteration, no ``==`` against a real tuple. ``tm_wday`` is 0=Monday ..
  6=Sunday and ``tm_yday`` is 1..366, both matching CPython's
  ``time.struct_time`` (which differs from C's ``struct tm``).
* ``localtime(secs=None)`` / ``gmtime(secs=None)`` -- broken-down local /
  UTC time (``localtime_r``/``gmtime_r``; ``localtime_s``/``gmtime_s`` on
  Windows -- the split lives in ``natpy_rt/time_native.h``). ``secs=None``
  means "now".
* ``mktime(t) -> float`` -- inverse of ``localtime`` (``std::mktime``;
  interprets ``t`` as local time).
* ``strftime(format, t=None) -> str`` -- C ``strftime``. **Deviation:**
  uses the passed ``struct_time``'s own ``tm_wday``/``tm_yday`` for
  ``%a``/``%j`` etc. rather than recomputing from the date (CPython does
  the same -- it trusts the tuple).
* ``asctime(t=None) -> str`` / ``ctime(secs=None) -> str`` -- the fixed
  24-character ``'Sun Jun 20 23:21:05 1993'`` form, built directly from
  the fields (not via a non-reentrant C ``asctime``/``ctime``).

Deliberately NOT implemented: ``process_time`` / ``thread_time`` (no
portable per-thread CPU clock without more platform glue and no caller);
``clock_gettime`` / ``CLOCK_*`` / ``pthread_*`` (POSIX-only raw surface);
``get_clock_info`` (introspection); ``strptime`` (a full parser -- add
when a caller needs it); ``tzset`` / ``timezone`` / ``altzone`` /
``tzname`` / ``daylight`` (process-global tz state).
"""
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__, __noexcept__


__cpp_include__("<chrono>")
__cpp_include__("<thread>")
__cpp_include__("<natpy_rt/time_native.h>")


class struct_time:
    tm_year: int
    tm_mon: int
    tm_mday: int
    tm_hour: int
    tm_min: int
    tm_sec: int
    tm_wday: int
    tm_yday: int
    tm_isdst: int

    def __init__(self, tm_year: int, tm_mon: int, tm_mday: int, tm_hour: int,
                 tm_min: int, tm_sec: int, tm_wday: int, tm_yday: int,
                 tm_isdst: int) -> None:
        self.tm_year = tm_year
        self.tm_mon = tm_mon
        self.tm_mday = tm_mday
        self.tm_hour = tm_hour
        self.tm_min = tm_min
        self.tm_sec = tm_sec
        self.tm_wday = tm_wday
        self.tm_yday = tm_yday
        self.tm_isdst = tm_isdst


@__noexcept__
def time() -> float:
    return __emit_cpp__[float](
        "std::chrono::duration<double>("
        "std::chrono::system_clock::now().time_since_epoch()).count()"
    )


@__noexcept__
def time_ns() -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>("
        "std::chrono::system_clock::now().time_since_epoch()).count())"
    )


@__noexcept__
def monotonic() -> float:
    return __emit_cpp__[float](
        "std::chrono::duration<double>("
        "std::chrono::steady_clock::now().time_since_epoch()).count()"
    )


@__noexcept__
def monotonic_ns() -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(std::chrono::duration_cast<std::chrono::nanoseconds>("
        "std::chrono::steady_clock::now().time_since_epoch()).count())"
    )


def perf_counter() -> float:
    return monotonic()


def perf_counter_ns() -> int:
    return monotonic_ns()


def sleep(seconds: float) -> None:
    if seconds < 0.0:
        raise ValueError("sleep length must be non-negative")
    __emit_cpp__("""
#if defined(NATPY_RT_NO_GC)
    // The time serves to destroy what this thread's releases left over (memory-model.md, 4b).
    const auto start = std::chrono::steady_clock::now();
    const double wanted = seconds;
    for (bool more = true; more && seconds > 0.0;) {
        more = NatPy::rt::natpy_rt_release_some();
        seconds = wanted - std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
    }
#endif
    std::this_thread::sleep_for(std::chrono::duration<double>(seconds));
""")


class _Tm:
    """Mutable carrier for one `fill_tm` result (NatPy has no C-side
    multiple return)."""

    ok: bool
    year: int
    mon: int
    mday: int
    hour: int
    minute: int
    sec: int
    wday: int
    yday: int
    isdst: int

    def __init__(self) -> None:
        self.ok = False
        self.year = 0
        self.mon = 0
        self.mday = 0
        self.hour = 0
        self.minute = 0
        self.sec = 0
        self.wday = 0
        self.yday = 0
        self.isdst = 0


@__noexcept__
def _c_fill_tm(secs: float, local: int, out: _Tm) -> None:
    __emit_cpp__("""
    {
        int64_t y, mo, md, h, mi, se, wd, yd, ds;
        int rc = NatPy::rt::time_rt::fill_tm(secs, static_cast<int>(local),
            &y, &mo, &md, &h, &mi, &se, &wd, &yd, &ds);
        out->ok = (rc == 0);
        out->year = y;
        out->mon = mo;
        out->mday = md;
        out->hour = h;
        out->minute = mi;
        out->sec = se;
        out->wday = wd;
        out->yday = yd;
        out->isdst = ds;
    }
    """)


def _to_struct_time(secs: float | None, local: int) -> struct_time:
    box: _Tm = _Tm()
    _c_fill_tm(time() if secs is None else secs, local, box)
    if not box.ok:
        raise OSError("time value out of range")
    return struct_time(box.year, box.mon, box.mday, box.hour, box.minute,
                       box.sec, box.wday, box.yday, box.isdst)


def localtime(secs: float | None = None) -> struct_time:
    return _to_struct_time(secs, 1)


def gmtime(secs: float | None = None) -> struct_time:
    return _to_struct_time(secs, 0)


@__noexcept__
def mktime(t: struct_time) -> float:
    return __emit_cpp__[float]("""
    NatPy::rt::time_rt::do_mktime(t->tm_year, t->tm_mon, t->tm_mday,
        t->tm_hour, t->tm_min, t->tm_sec, t->tm_wday, t->tm_yday, t->tm_isdst)
    """)


def _c_strftime(fmt: str, t: struct_time) -> str:
    return __emit_cpp__[str]("""
    NatPy::rt::natpy_make_ref<str>(NatPy::rt::time_rt::do_strftime(fmt->c_str(),
        t->tm_year, t->tm_mon, t->tm_mday, t->tm_hour, t->tm_min, t->tm_sec,
        t->tm_wday, t->tm_yday, t->tm_isdst))
    """)


def strftime(format: str, t: struct_time | None = None) -> str:
    return _c_strftime(format, localtime() if t is None else t)


_WDAY_ABBR: list[str] = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MON_ABBR: list[str] = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
                        "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def asctime(t: struct_time | None = None) -> str:
    st: struct_time = localtime() if t is None else t
    if st.tm_mon < 1 or st.tm_mon > 12:
        raise ValueError("month out of range")
    if st.tm_wday < 0:
        raise ValueError("day of week out of range")
    return (f"{_WDAY_ABBR[st.tm_wday % 7]} {_MON_ABBR[st.tm_mon - 1]}{st.tm_mday:3d} "
            f"{st.tm_hour:02d}:{st.tm_min:02d}:{st.tm_sec:02d} {st.tm_year}")


def ctime(secs: float | None = None) -> str:
    return asctime(localtime(secs))
