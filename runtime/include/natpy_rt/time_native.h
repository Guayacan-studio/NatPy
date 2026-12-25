#pragma once

// Platform glue for `time.py` (docs/05-stdlib/modules.md -- landed early
// for Wave 4's `logging`/`threading`).
//
// The broken-down-time calls (`localtime`/`gmtime`) have no portable
// re-entrant spelling: POSIX has `localtime_r`/`gmtime_r`, Microsoft's
// CRT has `localtime_s`/`gmtime_s` with a swapped argument order and an
// `errno_t` return. `@__cpp_include__` has no conditional form, so the
// split lives here in one header behind its own `#ifdef`, the same shape
// `io_native.h`/`os_native.h` already use.
//
// Every entry point deals only in raw scalars -- never a generated NatPy
// type. `time.py` turns the out-params into a `struct_time`.
//
// `wday`/`yday` are returned in CPython's convention, not C's:
//   * wday: Monday=0 .. Sunday=6   (C `struct tm` has Sunday=0)
//   * yday: 1 .. 366               (C `struct tm` has 0 .. 365)
// and taken back in the same convention by `make_tm_`.

#include <cstdint>
#include <cstring>
#include <ctime>
#include <string>

#include "detail/exception_fwd.h"

namespace NatPy {
namespace rt {
namespace time_rt {

// seconds-since-epoch -> broken-down time. `local != 0` selects localtime,
// else UTC. Returns 0 on success, -1 on failure.
inline int fill_tm(double secs, int local, int64_t* year, int64_t* mon,
                   int64_t* mday, int64_t* hour, int64_t* minute, int64_t* sec,
                   int64_t* wday, int64_t* yday, int64_t* isdst) {
    std::time_t t = static_cast<std::time_t>(secs);
    std::tm bt;
#if defined(_WIN32)
    errno_t e = local ? ::localtime_s(&bt, &t) : ::gmtime_s(&bt, &t);
    if (e != 0) return -1;
#else
    std::tm* r = local ? ::localtime_r(&t, &bt) : ::gmtime_r(&t, &bt);
    if (r == nullptr) return -1;
#endif
    *year = bt.tm_year + 1900;
    *mon = bt.tm_mon + 1;
    *mday = bt.tm_mday;
    *hour = bt.tm_hour;
    *minute = bt.tm_min;
    *sec = bt.tm_sec;
    *wday = (bt.tm_wday + 6) % 7;
    *yday = bt.tm_yday + 1;
    *isdst = bt.tm_isdst;
    return 0;
}

// Build a C `struct tm` from CPython-convention fields (see header note).
inline std::tm make_tm_(int64_t year, int64_t mon, int64_t mday, int64_t hour,
                        int64_t minute, int64_t sec, int64_t wday, int64_t yday,
                        int64_t isdst) {
    std::tm bt{};
    bt.tm_year = static_cast<int>(year - 1900);
    bt.tm_mon = static_cast<int>(mon - 1);
    bt.tm_mday = static_cast<int>(mday);
    bt.tm_hour = static_cast<int>(hour);
    bt.tm_min = static_cast<int>(minute);
    bt.tm_sec = static_cast<int>(sec);
    bt.tm_wday = static_cast<int>((wday + 1) % 7);
    bt.tm_yday = static_cast<int>(yday - 1);
    bt.tm_isdst = static_cast<int>(isdst);
    return bt;
}

// time.mktime(): interprets the fields as LOCAL time, returns epoch seconds.
inline double do_mktime(int64_t year, int64_t mon, int64_t mday, int64_t hour,
                        int64_t minute, int64_t sec, int64_t wday, int64_t yday,
                        int64_t isdst) {
    std::tm bt = make_tm_(year, mon, mday, hour, minute, sec, wday, yday, isdst);
    return static_cast<double>(::mktime(&bt));
}

// time.strftime(): formats the fields with C `strftime`. Uses the
// struct_time's own `wday`/`yday` for `%a`/`%j` etc. rather than
// recomputing them (matches CPython, which trusts the passed tuple).
inline std::string do_strftime(const char* fmt, int64_t year, int64_t mon,
                               int64_t mday, int64_t hour, int64_t minute,
                               int64_t sec, int64_t wday, int64_t yday,
                               int64_t isdst) {
    std::tm bt = make_tm_(year, mon, mday, hour, minute, sec, wday, yday, isdst);
    char buf[1024];
#if defined(_WIN32)
    // The CRT ends the process at a directive it does not know; CPython refuses it.
    for (const char* p = fmt; (p = std::strchr(p, '%')) != nullptr; ++p) {
        ++p;
        if (*p == '#' || *p == 'E' || *p == 'O') ++p;
        if (*p == '\0' || std::strchr("aAbBcCdDeFgGhHIjmMnprRStTuUVwWxXyYzZ%", *p) == nullptr) {
            natpy_throw_value_error("Invalid format string");
        }
    }
#endif
    const size_t n = ::strftime(buf, sizeof(buf), fmt, &bt);
    return std::string(buf, n);
}

}  // namespace time_rt
}  // namespace rt
}  // namespace NatPy
