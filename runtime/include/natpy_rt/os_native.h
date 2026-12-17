#pragma once

// Platform glue for `os.py` (docs/05-stdlib/modules.md): environment, the
// fd layer, the filesystem namespace, metadata/traversal, and process
// control.
//
// Every entry point here deals only in raw `char*`/`int`/`int64_t`/
// `double` -- never a generated NatPy type (`str`/`bytes`/`list`). The
// code that turns a raw buffer into a NatPy `bytes`/`str` lives in
// `os.py`'s own `__emit_cpp__` text (the `zlib.py`/`io.py` pattern).
//
// TWO HARD RULES this header exists to enforce:
//
// 1. `struct stat`'s `st_atime`/`st_mtime`/`st_ctime` are OBJECT-LIKE
//    MACROS on macOS (`<sys/stat.h>`: `#define st_mtime st_mtimespec
//    .tv_sec`) and on glibc. `os.py` declares a `stat_result` class with
//    fields literally named `st_mtime`, so those macros MUST be
//    `undef_capture`d away on the Python side -- which means no
//    `__emit_cpp__` text in `os.py` can ever read `sb.st_mtime` itself.
//    Every `struct stat` field read therefore happens HERE, where the
//    macros are still live, handed back through plain out-params.
//
// 2. A macro that is not defined on every platform (`O_BINARY`, `SIGKILL`)
//    cannot use `undef_capture`'s value-accessor form (referencing an
//    absent macro in the generated accessor body is a hard compile error,
//    cpp-glue.md's "Known limitation"). It needs a hand-rolled `#ifdef`
//    accessor -- and that accessor must live HERE, not in `os.py`, because
//    `os.py`'s own generated `.cpp` permanently `#undef`s every captured
//    name BEFORE the module body, so an `#ifdef SIGKILL` written in
//    `os.py` would always take the `#else` branch.
//
// Errno convention, uniform across this header and identical to the one
// `os.py`'s existing `_raise_errno` already consumes: an `int`-returning
// call returns 0 on success and -1 (or negative) on failure with `errno`
// left set by whichever platform call ran. A handle-returning call
// returns 0 on failure, likewise with `errno` set.

#if defined(_WIN32)
#include <direct.h>
#include <io.h>
#include <process.h>
#include <windows.h>
#else
#include <dirent.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

#if defined(__APPLE__)
#include <TargetConditionals.h>
#include <crt_externs.h>
#endif

// A platform whose sandbox forbids child processes (an Xbox title, an iOS app): the process-spawning calls
// below report ENOSYS instead of calling into a facility that can only fail.
#if defined(_GAMING_XBOX) || (defined(TARGET_OS_IPHONE) && TARGET_OS_IPHONE)
#define NATPY_OS_NO_CHILD_PROCESSES 1
#endif

#include <fcntl.h>
#include <sys/stat.h>
#include <sys/types.h>

#include <cerrno>
#include <cmath>
#include <csignal>  // for ::kill's declaration only; signal *numbers* live in signal.py
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#if !defined(_WIN32) && !defined(__APPLE__)
// libc's own variable: declared at global scope with C linkage, since a block-scope `extern` inside a namespace
// would name a member of that namespace instead.
extern "C" char** environ;
#endif

namespace NatPy {
namespace rt {
namespace os {

// ===================================================================== //
// Environment, chdir, getpid, errno                                     //
// ===================================================================== //

inline char** environ_block() {
#if defined(_WIN32)
    return _environ;
#elif defined(__APPLE__)
    return *_NSGetEnviron();
#else
    return ::environ;
#endif
}

inline const char* getenv_(const char* name) { return std::getenv(name); }

// os.putenv(name, value) -- sets `name=value` in the process environment,
// overwriting. POSIX `setenv(..., overwrite=1)` / Windows `_putenv_s`.
inline int putenv_(const char* name, const char* value) {
#if defined(_WIN32)
    return ::_putenv_s(name, value);
#else
    return ::setenv(name, value, /*overwrite=*/1);
#endif
}

// os.unsetenv(name) -- removes `name` from the environment (a no-op if it
// was already absent). Windows has no `unsetenv`; `_putenv_s(name, "")`
// deletes the variable there.
inline int unsetenv_(const char* name) {
#if defined(_WIN32)
    return ::_putenv_s(name, "");
#else
    return ::unsetenv(name);
#endif
}

inline int chdir_(const char* path) {
#if defined(_WIN32)
    return ::_chdir(path);
#else
    return ::chdir(path);
#endif
}

// os.getcwd() -- writes the NUL-terminated working directory into `buf`
// (capacity `n`). Returns 0 on success, -1 with `errno` set on failure
// (`ERANGE` when `n` is too small for the path).
inline int getcwd_(char* buf, size_t n) {
#if defined(_WIN32)
    return ::_getcwd(buf, static_cast<int>(n)) != nullptr ? 0 : -1;
#else
    return ::getcwd(buf, n) != nullptr ? 0 : -1;
#endif
}

inline int64_t getpid_() {
#if defined(_GAMING_XBOX)
    return static_cast<int64_t>(::GetCurrentProcessId());
#elif defined(_WIN32)
    return static_cast<int64_t>(::_getpid());
#else
    return static_cast<int64_t>(::getpid());
#endif
}

inline int64_t last_errno() { return static_cast<int64_t>(errno); }
inline void set_errno(int64_t v) { errno = static_cast<int>(v); }

inline int64_t c_enoent() { return static_cast<int64_t>(ENOENT); }
inline int64_t c_eacces() { return static_cast<int64_t>(EACCES); }
inline int64_t c_eexist() { return static_cast<int64_t>(EEXIST); }
inline int64_t c_einval() { return static_cast<int64_t>(EINVAL); }
inline int64_t c_enotdir() {
#ifdef ENOTDIR
    return static_cast<int64_t>(ENOTDIR);
#else
    return INT64_C(-1);
#endif
}
inline int64_t c_eisdir() {
#ifdef EISDIR
    return static_cast<int64_t>(EISDIR);
#else
    return INT64_C(-1);
#endif
}
inline int64_t c_enotempty() {
#ifdef ENOTEMPTY
    return static_cast<int64_t>(ENOTEMPTY);
#else
    return INT64_C(-1);
#endif
}
inline int64_t c_exdev() {
#ifdef EXDEV
    return static_cast<int64_t>(EXDEV);
#else
    return INT64_C(-1);
#endif
}
inline int64_t c_eopnotsupp() {
#ifdef EOPNOTSUPP
    return static_cast<int64_t>(EOPNOTSUPP);
#elif defined(ENOTSUP)
    return static_cast<int64_t>(ENOTSUP);
#else
    return INT64_C(-1);
#endif
}

// ===================================================================== //
// Non-universal macro constants (RULE 2 above)                          //
// ===================================================================== //

// The POSIX `open()` flags. MSVC's `<fcntl.h>` defines only the `_O_*`
// spellings unless `_CRT_DECLARE_NONSTDC_NAMES` is on (it is not in this
// build), so every flag is resolved from whichever spelling the
// platform's `<fcntl.h>` actually provides -- the same shape as
// `c_o_binary` below. `os.py` still `undef_capture`s the bare `O_*`
// names so its module-level `O_RDONLY` variable can exist without
// colliding with the macro where one is defined; these accessors give
// that variable a portable value on every platform, including MSVC where
// the bare macro never existed.
inline int64_t c_o_rdonly() {
#if defined(O_RDONLY)
    return static_cast<int64_t>(O_RDONLY);
#elif defined(_O_RDONLY)
    return static_cast<int64_t>(_O_RDONLY);
#else
    return INT64_C(0);
#endif
}
inline int64_t c_o_wronly() {
#if defined(O_WRONLY)
    return static_cast<int64_t>(O_WRONLY);
#elif defined(_O_WRONLY)
    return static_cast<int64_t>(_O_WRONLY);
#else
    return INT64_C(1);
#endif
}
inline int64_t c_o_rdwr() {
#if defined(O_RDWR)
    return static_cast<int64_t>(O_RDWR);
#elif defined(_O_RDWR)
    return static_cast<int64_t>(_O_RDWR);
#else
    return INT64_C(2);
#endif
}
inline int64_t c_o_creat() {
#if defined(O_CREAT)
    return static_cast<int64_t>(O_CREAT);
#elif defined(_O_CREAT)
    return static_cast<int64_t>(_O_CREAT);
#else
    return INT64_C(0);
#endif
}
inline int64_t c_o_excl() {
#if defined(O_EXCL)
    return static_cast<int64_t>(O_EXCL);
#elif defined(_O_EXCL)
    return static_cast<int64_t>(_O_EXCL);
#else
    return INT64_C(0);
#endif
}
inline int64_t c_o_trunc() {
#if defined(O_TRUNC)
    return static_cast<int64_t>(O_TRUNC);
#elif defined(_O_TRUNC)
    return static_cast<int64_t>(_O_TRUNC);
#else
    return INT64_C(0);
#endif
}
inline int64_t c_o_append() {
#if defined(O_APPEND)
    return static_cast<int64_t>(O_APPEND);
#elif defined(_O_APPEND)
    return static_cast<int64_t>(_O_APPEND);
#else
    return INT64_C(0);
#endif
}

// Windows-only `O_BINARY`. 0 elsewhere, which is exactly the right value:
// on POSIX there is no text/binary distinction, so OR-ing 0 is a no-op and
// `os.O_BINARY` stays a usable, portable flag in NatPy source.
inline int64_t c_o_binary() {
#ifdef O_BINARY
    return static_cast<int64_t>(O_BINARY);
#elif defined(_O_BINARY)
    return static_cast<int64_t>(_O_BINARY);
#else
    return INT64_C(0);
#endif
}

// ===================================================================== //
// File-descriptor layer                                                 //
// ===================================================================== //

#if defined(_WIN32)
// MSVC's CRT calls the "invalid parameter handler" -- which by default
// terminates the process via `__fastfail` -- when a low-level fd call
// (`_close`/`_read`/`_write`/`_commit`) is handed a bad descriptor. NatPy
// code legitimately does this (e.g. `os.close` of an already-closed fd
// must raise `OSError`, not abort), so install a no-op handler once, the
// way CPython's `_Py_BEGIN_SUPPRESS_IPH` does. Process-wide and
// idempotent; every fd entry point below calls it first.
inline void suppress_iph_() {
    // natpy-state: installs the same process-wide handler from whichever image runs first; a second install is a no-op
    static const int done = []() {
        ::_set_invalid_parameter_handler(
            [](const wchar_t*, const wchar_t*, const wchar_t*, unsigned int,
               uintptr_t) {});
        return 0;
    }();
    (void)done;
}
#else
inline void suppress_iph_() {}
#endif

// os.open(). `mode` is ignored on Windows (`_open` honors only
// `_S_IREAD`/`_S_IWRITE`). Returns the new fd, or -1 with `errno` set.
inline int64_t open_(const char* path, int64_t flags, int64_t mode) {
    suppress_iph_();
#if defined(_WIN32)
    return static_cast<int64_t>(
        ::_open(path, static_cast<int>(flags), static_cast<int>(mode)));
#else
    return static_cast<int64_t>(
        ::open(path, static_cast<int>(flags), static_cast<mode_t>(mode)));
#endif
}

// Returns 0 on success, -1 with `errno` set on failure.
inline int close_(int64_t fd) {
    suppress_iph_();
#if defined(_WIN32)
    return ::_close(static_cast<int>(fd));
#else
    return ::close(static_cast<int>(fd));
#endif
}

// Reads at most `n` bytes into `buf`. Returns the byte count (>= 0), or
// -1 with `errno` set.
inline int64_t read_(int64_t fd, void* buf, int64_t n) {
    suppress_iph_();
#if defined(_WIN32)
    return static_cast<int64_t>(
        ::_read(static_cast<int>(fd), buf, static_cast<unsigned int>(n)));
#else
    return static_cast<int64_t>(
        ::read(static_cast<int>(fd), buf, static_cast<size_t>(n)));
#endif
}

// Writes at most `n` bytes from `buf`. Returns the byte count written
// (>= 0), or -1 with `errno` set.
inline int64_t write_(int64_t fd, const void* buf, int64_t n) {
    suppress_iph_();
#if defined(_WIN32)
    return static_cast<int64_t>(
        ::_write(static_cast<int>(fd), buf, static_cast<unsigned int>(n)));
#else
    return static_cast<int64_t>(
        ::write(static_cast<int>(fd), buf, static_cast<size_t>(n)));
#endif
}

// os.pipe(). Fills `*rfd`/`*wfd`. Returns 0 on success, -1 on failure.
// Both ends are made non-inheritable, matching CPython's os_pipe_impl
// (posixmodule.c): `_pipe(fds, 65536, _O_BINARY | _O_NOINHERIT)` on
// Windows; `pipe2(O_CLOEXEC)` where available, else `pipe()` + explicit
// `FD_CLOEXEC`, elsewhere.
inline int pipe_(int64_t* rfd, int64_t* wfd) {
    int fds[2];
#if defined(_GAMING_XBOX)
    // the console partition has no CRT pipes: os.pipe() raises OSError(ENOSYS)
    errno = ENOSYS;
    return -1;
#elif defined(_WIN32)
    if (::_pipe(fds, 65536, _O_BINARY | _O_NOINHERIT) != 0) return -1;
#elif defined(__linux__) && defined(O_CLOEXEC)
    if (::pipe2(fds, O_CLOEXEC) != 0) return -1;
#else
    if (::pipe(fds) != 0) return -1;
#ifdef FD_CLOEXEC
    ::fcntl(fds[0], F_SETFD, ::fcntl(fds[0], F_GETFD) | FD_CLOEXEC);
    ::fcntl(fds[1], F_SETFD, ::fcntl(fds[1], F_GETFD) | FD_CLOEXEC);
#endif
#endif
    *rfd = static_cast<int64_t>(fds[0]);
    *wfd = static_cast<int64_t>(fds[1]);
    return 0;
}

// os.fsync(fd). Returns 0 on success, -1 with `errno` set.
inline int fsync_(int64_t fd) {
    suppress_iph_();
#if defined(_WIN32)
    return ::_commit(static_cast<int>(fd));
#else
    return ::fsync(static_cast<int>(fd));
#endif
}

// os.sync(). No Windows equivalent (there is no documented "flush every
// mounted volume" call outside privileged per-volume `FlushFileBuffers`),
// so it is a no-op there and `os.py` documents the gap. POSIX `sync()`
// returns void, so this always returns 0.
inline int sync_() {
#if defined(_WIN32)
    return 0;
#else
    ::sync();
    return 0;
#endif
}

// ===================================================================== //
// Filesystem namespace                                                  //
// ===================================================================== //

inline int mkdir_(const char* path, int64_t mode) {
#if defined(_WIN32)
    (void)mode;  // Windows `_mkdir` has no mode argument.
    return ::_mkdir(path);
#else
    return ::mkdir(path, static_cast<mode_t>(mode));
#endif
}

inline int rmdir_(const char* path) {
#if defined(_WIN32)
    return ::_rmdir(path);
#else
    return ::rmdir(path);
#endif
}

// os.remove()/os.unlink() -- one call, two Python names.
inline int unlink_(const char* path) {
#if defined(_WIN32)
    return ::_unlink(path);
#else
    return ::unlink(path);
#endif
}

// os.rename(). CPython (posixmodule.c internal_rename) calls
// `MoveFileExW(src, dst, /*flags=*/0)` on Windows -- NO
// `MOVEFILE_REPLACE_EXISTING` -- so an existing `dst` makes it FAIL, the
// documented Windows-vs-POSIX split (`os.rename` silently replaces on
// POSIX). This reproduces that split rather than papering over it.
inline int rename_(const char* src, const char* dst) {
#if defined(_WIN32)
    if (::MoveFileExA(src, dst, 0)) return 0;
    DWORD e = ::GetLastError();
    errno = (e == ERROR_ALREADY_EXISTS || e == ERROR_FILE_EXISTS) ? EEXIST : EINVAL;
    return -1;
#else
    return ::rename(src, dst);
#endif
}

// os.replace(). `rename` with replace semantics on BOTH platforms
// (posixmodule.c: `flags = is_replace ? MOVEFILE_REPLACE_EXISTING : 0`)
// -- the whole reason `os.replace` is a separate name from `os.rename`.
inline int replace_(const char* src, const char* dst) {
#if defined(_WIN32)
    if (::MoveFileExA(src, dst, MOVEFILE_REPLACE_EXISTING)) return 0;
    errno = EINVAL;
    return -1;
#else
    return ::rename(src, dst);
#endif
}

// ===================================================================== //
// time conversions (shared by stat_fill + utime_)                       //
// ===================================================================== //

// Splits a `double` seconds value into whole seconds + [0, 1e9) nanoseconds
// exactly the way CPython's `_PyTime_ObjectToTimespec(..., ROUND_FLOOR)`
// does (Python/pytime.c `pytime_double_to_denominator`): modf toward zero
// plus a borrow correction, which equals floor for negatives. The
// `volatile` defeats FP contraction, matching CPython.
inline void split_secs_ns_(double d, int64_t* sec, long* nsec) {
    double intpart;
    volatile double frac = std::modf(d, &intpart);
    frac *= 1e9;
    frac = std::floor(frac);
    if (frac >= 1e9) {
        frac -= 1e9;
        intpart += 1.0;
    } else if (frac < 0) {
        frac += 1e9;
        intpart -= 1.0;
    }
    *sec = static_cast<int64_t>(intpart);
    *nsec = static_cast<long>(frac);
}

#if defined(_WIN32)
// FILETIME (100-ns ticks since 1601-01-01) -> POSIX time, split into a
// `double` seconds value (`sec + 1e-9*nsec`, CPython's `fill_time`) AND
// the exact integer `sec*10^9 + nsec` (CPython's `st_mtime_ns`, computed
// with Python ints -- so it must be derived from the FILETIME integer,
// NOT from the lossy `double`: `secs * 1e9` at epoch ~1.7e9 overflows a
// double's 52-bit mantissa). 11644473600 = the 1601->1970 gap in whole
// seconds.
inline void filetime_split_(const FILETIME& ft, double* secs_out, int64_t* ns_out) {
    int64_t v;
    std::memcpy(&v, &ft, sizeof(v));
    int64_t sec = v / INT64_C(10000000) - INT64_C(11644473600);
    int64_t nsec = (v % INT64_C(10000000)) * 100;
    *secs_out = static_cast<double>(sec) + 1e-9 * static_cast<double>(nsec);
    *ns_out = sec * INT64_C(1000000000) + nsec;
}

// POSIX seconds (as a double) -> FILETIME, CPython's
// `_Py_time_t_to_FILE_TIME` (Python/fileutils.c).
inline void secs_to_filetime_(double t, FILETIME* out) {
    int64_t sec;
    long nsec;
    split_secs_ns_(t, &sec, &nsec);
    int64_t v = (sec + INT64_C(11644473600)) * INT64_C(10000000) + nsec / 100;
    std::memcpy(out, &v, sizeof(v));
}
#endif

// ===================================================================== //
// stat                                                                  //
// ===================================================================== //

// RULE 1 above: every `struct stat` field read lives here, where
// `st_mtime`/`st_atime`/`st_ctime` are still live macros (only the exact
// token `st_mtime` is replaced -- `st_mtim`/`st_mtimespec` are distinct
// identifiers and read straight through). `os.py` gets plain out-params.
//
// Sub-second timestamps match CPython's own precision per platform
// (`_pystat_fromstructstat` + `fill_time`): `sec + 1e-9*nsec` from the
// `struct timespec` members on POSIX (Linux `st_mtim`, macOS
// `st_mtimespec`), and from the 100-ns `FILETIME`s on Windows (where
// `_stat64` reports whole seconds only, so `GetFileAttributesExA` gives
// the sub-second part). The `*_ns` out-params are the exact integer
// `sec*10^9 + nsec` (CPython's `st_mtime_ns`), for fixtures that want a
// float-ULP-free assertion. On Windows `st_ctime`/`ctime_ns` is the
// CREATION time, matching CPython's `win32_xstat` (`st_ctime =
// st_birthtime`).
//
// `follow` selects `stat` (true) vs `lstat` (false). Windows `_stat64`
// and `GetFileAttributesExA` both follow, so `follow=false` degrades
// there (documented in `os.py`).
//
// Returns 0 on success, -1 with `errno` set.
inline int stat_fill(const char* path, int follow, int64_t* st_mode,
                     int64_t* st_ino, int64_t* st_dev, int64_t* st_nlink,
                     int64_t* st_uid, int64_t* st_gid, int64_t* st_size,
                     double* atime, double* mtime, double* ctime_out,
                     int64_t* atime_ns, int64_t* mtime_ns, int64_t* ctime_ns) {
#if defined(_WIN32)
    (void)follow;
    struct __stat64 sb;
    if (::_stat64(path, &sb) != 0) return -1;
    *st_uid = 0;
    *st_gid = 0;
    *st_mode = static_cast<int64_t>(sb.st_mode);
    *st_ino = static_cast<int64_t>(sb.st_ino);
    *st_dev = static_cast<int64_t>(sb.st_dev);
    *st_nlink = static_cast<int64_t>(sb.st_nlink);
    *st_size = static_cast<int64_t>(sb.st_size);
    WIN32_FILE_ATTRIBUTE_DATA fad;
    if (::GetFileAttributesExA(path, GetFileExInfoStandard, &fad)) {
        filetime_split_(fad.ftLastAccessTime, atime, atime_ns);
        filetime_split_(fad.ftLastWriteTime, mtime, mtime_ns);
        filetime_split_(fad.ftCreationTime, ctime_out, ctime_ns);
    } else {
        *atime = static_cast<double>(sb.st_atime);
        *mtime = static_cast<double>(sb.st_mtime);
        *ctime_out = static_cast<double>(sb.st_ctime);
        *atime_ns = static_cast<int64_t>(sb.st_atime) * INT64_C(1000000000);
        *mtime_ns = static_cast<int64_t>(sb.st_mtime) * INT64_C(1000000000);
        *ctime_ns = static_cast<int64_t>(sb.st_ctime) * INT64_C(1000000000);
    }
#else
    struct stat sb;
    int rc = follow ? ::stat(path, &sb) : ::lstat(path, &sb);
    if (rc != 0) return -1;
    *st_uid = static_cast<int64_t>(sb.st_uid);
    *st_gid = static_cast<int64_t>(sb.st_gid);
    *st_mode = static_cast<int64_t>(sb.st_mode);
    *st_ino = static_cast<int64_t>(sb.st_ino);
    *st_dev = static_cast<int64_t>(sb.st_dev);
    *st_nlink = static_cast<int64_t>(sb.st_nlink);
    *st_size = static_cast<int64_t>(sb.st_size);
#if defined(__APPLE__)
    const struct timespec at = sb.st_atimespec, mt = sb.st_mtimespec, ct = sb.st_ctimespec;
#else
    const struct timespec at = sb.st_atim, mt = sb.st_mtim, ct = sb.st_ctim;
#endif
    *atime = static_cast<double>(at.tv_sec) + 1e-9 * static_cast<double>(at.tv_nsec);
    *mtime = static_cast<double>(mt.tv_sec) + 1e-9 * static_cast<double>(mt.tv_nsec);
    *ctime_out = static_cast<double>(ct.tv_sec) + 1e-9 * static_cast<double>(ct.tv_nsec);
    *atime_ns = static_cast<int64_t>(at.tv_sec) * INT64_C(1000000000) + at.tv_nsec;
    *mtime_ns = static_cast<int64_t>(mt.tv_sec) * INT64_C(1000000000) + mt.tv_nsec;
    *ctime_ns = static_cast<int64_t>(ct.tv_sec) * INT64_C(1000000000) + ct.tv_nsec;
    return 0;
#endif
    return 0;
}

// `S_ISDIR`/`S_ISREG`/`S_ISLNK` are macros too, and MSVC defines none --
// so mode classification also lives here rather than in `os.py`.
inline int mode_isdir(int64_t mode) {
#if defined(_WIN32)
    return (static_cast<unsigned>(mode) & _S_IFMT) == _S_IFDIR ? 1 : 0;
#else
    return S_ISDIR(static_cast<mode_t>(mode)) ? 1 : 0;
#endif
}

inline int mode_isreg(int64_t mode) {
#if defined(_WIN32)
    return (static_cast<unsigned>(mode) & _S_IFMT) == _S_IFREG ? 1 : 0;
#else
    return S_ISREG(static_cast<mode_t>(mode)) ? 1 : 0;
#endif
}

inline int mode_islnk(int64_t mode) {
#if defined(_WIN32)
    (void)mode;
    return 0;  // `_stat64` never reports a link; see `stat_fill`'s note.
#else
    return S_ISLNK(static_cast<mode_t>(mode)) ? 1 : 0;
#endif
}

// ===================================================================== //
// Directory iteration (backs scandir/DirEntry/walk)                     //
// ===================================================================== //

// An opaque directory handle, handed to `os.py` as an `int64_t` the same
// way `io.py` carries a `FILE*`. On Windows the handle is a small heap
// struct because `FindFirstFileA` returns the FIRST entry with the
// handle, so the first `dir_next` must replay it.
#if defined(_WIN32)
struct DirHandle {
    HANDLE h;
    WIN32_FIND_DATAA data;
    int pending;  // 1 while `data` still holds an unconsumed entry
};
#endif

// Returns an opaque non-zero handle, or 0 with `errno` set.
inline int64_t dir_open(const char* path) {
#if defined(_WIN32)
    char pattern[MAX_PATH];
    std::snprintf(pattern, sizeof(pattern), "%s\\*", path);
    DirHandle* d = new DirHandle();
    d->h = ::FindFirstFileA(pattern, &d->data);
    if (d->h == INVALID_HANDLE_VALUE) {
        DWORD e = ::GetLastError();
        delete d;
        errno = (e == ERROR_PATH_NOT_FOUND || e == ERROR_FILE_NOT_FOUND)
                    ? ENOENT
                    : (e == ERROR_ACCESS_DENIED ? EACCES : EINVAL);
        return 0;
    }
    d->pending = 1;
    return reinterpret_cast<int64_t>(d);
#else
    return reinterpret_cast<int64_t>(::opendir(path));
#endif
}

// Advances to the next entry that is NOT "." or "..". Returns 1 when an
// entry was produced (its name copied into `name_out`, at most
// `name_cap - 1` bytes plus a NUL), 0 at end of directory, -1 on error.
//
// `*kind_out` is a cheap type hint from the platform's own directory
// record so the common case needs no extra `stat`: 0 = unknown (caller
// must stat), 1 = regular file, 2 = directory, 3 = symlink.
inline int dir_next(int64_t handle, char* name_out, int64_t name_cap,
                    int64_t* kind_out) {
    *kind_out = 0;
#if defined(_WIN32)
    DirHandle* d = reinterpret_cast<DirHandle*>(handle);
    for (;;) {
        if (!d->pending) {
            if (!::FindNextFileA(d->h, &d->data)) return 0;
        }
        d->pending = 0;
        const char* nm = d->data.cFileName;
        if (std::strcmp(nm, ".") == 0 || std::strcmp(nm, "..") == 0) continue;
        DWORD a = d->data.dwFileAttributes;
        if (a & FILE_ATTRIBUTE_REPARSE_POINT) {
            *kind_out = 3;
        } else if (a & FILE_ATTRIBUTE_DIRECTORY) {
            *kind_out = 2;
        } else {
            *kind_out = 1;
        }
        std::snprintf(name_out, static_cast<size_t>(name_cap), "%s", nm);
        return 1;
    }
#else
    DIR* d = reinterpret_cast<DIR*>(handle);
    for (;;) {
        errno = 0;
        struct dirent* e = ::readdir(d);
        if (e == nullptr) return errno == 0 ? 0 : -1;
        if (std::strcmp(e->d_name, ".") == 0 ||
            std::strcmp(e->d_name, "..") == 0)
            continue;
#if defined(DT_REG)
        if (e->d_type == DT_REG) *kind_out = 1;
        else if (e->d_type == DT_DIR) *kind_out = 2;
        else if (e->d_type == DT_LNK) *kind_out = 3;
#endif
        std::snprintf(name_out, static_cast<size_t>(name_cap), "%s", e->d_name);
        return 1;
    }
#endif
}

inline int dir_close(int64_t handle) {
#if defined(_WIN32)
    DirHandle* d = reinterpret_cast<DirHandle*>(handle);
    if (d->h != INVALID_HANDLE_VALUE) ::FindClose(d->h);
    delete d;
    return 0;
#else
    return ::closedir(reinterpret_cast<DIR*>(handle));
#endif
}

// ===================================================================== //
// utime / readlink                                                      //
// ===================================================================== //

// os.utime(path, times). `use_times = 0` -> "set both to now" (CPython's
// `times=None`); otherwise `atime`/`mtime` are POSIX epoch seconds.
// Nanosecond-precise on POSIX (`utimensat(AT_FDCWD, path, ts, 0)`,
// CPython's `utime_default`) and 100-ns-precise on Windows (`SetFileTime`
// on a `CreateFileA` handle, CPython's `os_utime_impl` Windows branch) --
// so a round trip through `stat().st_mtime` matches on both.
// Returns 0 on success, -1 with `errno` set.
inline int utime_(const char* path, int use_times, double atime, double mtime) {
#if defined(_WIN32)
    HANDLE h = ::CreateFileA(path, FILE_WRITE_ATTRIBUTES, 0, nullptr, OPEN_EXISTING,
                             FILE_FLAG_BACKUP_SEMANTICS, nullptr);
    if (h == INVALID_HANDLE_VALUE) {
        DWORD e = ::GetLastError();
        errno = (e == ERROR_FILE_NOT_FOUND || e == ERROR_PATH_NOT_FOUND) ? ENOENT
                : (e == ERROR_ACCESS_DENIED ? EACCES : EINVAL);
        return -1;
    }
    FILETIME fa, fm;
    if (!use_times) {
        ::GetSystemTimeAsFileTime(&fm);
        fa = fm;
    } else {
        secs_to_filetime_(atime, &fa);
        secs_to_filetime_(mtime, &fm);
    }
    BOOL ok = ::SetFileTime(h, nullptr, &fa, &fm);
    ::CloseHandle(h);
    if (!ok) {
        errno = EACCES;
        return -1;
    }
    return 0;
#else
    if (!use_times) return ::utimensat(AT_FDCWD, path, nullptr, 0);
    struct timespec ts[2];
    int64_t s;
    long ns;
    split_secs_ns_(atime, &s, &ns);
    ts[0].tv_sec = static_cast<time_t>(s);
    ts[0].tv_nsec = ns;
    split_secs_ns_(mtime, &s, &ns);
    ts[1].tv_sec = static_cast<time_t>(s);
    ts[1].tv_nsec = ns;
    return ::utimensat(AT_FDCWD, path, ts, 0);
#endif
}

// os.readlink(). Copies the link target into `buf` (NUL-terminated).
// Returns the target length on success, -1 with `errno` set on failure.
//
// Windows: STUB (EINVAL). CPython's `os_readlink_impl` needs
// `CreateFileW(FILE_FLAG_OPEN_REPARSE_POINT)` +
// `DeviceIoControl(FSCTL_GET_REPARSE_POINT)` and hand-parsing a
// `REPARSE_DATA_BUFFER` -- ~80 lines of Windows internals for a call no
// NatPy consumer has asked for. `os.py` turns the EINVAL into a plain
// `OSError`.
inline int64_t readlink_(const char* path, char* buf, int64_t cap) {
#if defined(_WIN32)
    (void)path;
    (void)buf;
    (void)cap;
    errno = EINVAL;
    return -1;
#else
    ssize_t n = ::readlink(path, buf, static_cast<size_t>(cap) - 1);
    if (n < 0) return -1;
    buf[n] = '\0';
    return static_cast<int64_t>(n);
#endif
}

// ===================================================================== //
// Process control                                                       //
// ===================================================================== //

// os.kill(pid, sig). Returns 0 on success, -1 with `errno` set.
//
// Windows mirrors CPython's `os_kill_impl` (posixmodule.c) minus the
// console-control branch: CPython maps `CTRL_C_EVENT`/`CTRL_BREAK_EVENT`
// to `GenerateConsoleCtrlEvent` and EVERYTHING ELSE to
// `OpenProcess(PROCESS_ALL_ACCESS)` + `TerminateProcess(handle, sig)` +
// `CloseHandle`. `os.py` exposes only SIGTERM/SIGKILL/SIGINT (no
// CTRL_*_EVENT), so the terminate path is the only reachable one, and
// `PROCESS_TERMINATE` is the minimal right.
inline int kill_(int64_t pid, int64_t sig) {
#if defined(_WIN32)
    HANDLE h = ::OpenProcess(PROCESS_TERMINATE, FALSE, static_cast<DWORD>(pid));
    if (h == nullptr) {
        errno = (::GetLastError() == ERROR_INVALID_PARAMETER) ? ESRCH : EPERM;
        return -1;
    }
    BOOL ok = ::TerminateProcess(h, static_cast<UINT>(sig));
    ::CloseHandle(h);
    if (!ok) {
        errno = EPERM;
        return -1;
    }
    return 0;
#else
    return ::kill(static_cast<pid_t>(pid), static_cast<int>(sig));
#endif
}

// os.popen(cmd, mode). Returns an opaque non-zero handle (a `FILE*`
// reinterpreted, `io.py`'s `_c_fopen` convention), or 0 with `errno` set.
//
// Windows `_popen` works ONLY from a console application. NatPy emits
// console executables, so this is fine for every current consumer;
// `os.py` documents it.
inline int64_t popen_(const char* cmd, const char* mode) {
#if defined(NATPY_OS_NO_CHILD_PROCESSES)
    // the platform has no child processes: os.popen() raises OSError(ENOSYS)
    (void)cmd;
    (void)mode;
    errno = ENOSYS;
    return 0;
#elif defined(_WIN32)
    return reinterpret_cast<int64_t>(::_popen(cmd, mode));
#else
    return reinterpret_cast<int64_t>(::popen(cmd, mode));
#endif
}

// Closes a `popen_` handle and returns the child's exit STATUS in exactly
// the encoding CPython's `os.popen(...).close()` uses (`os._wrap_close.
// close`, Lib/os.py): 0 -> the caller maps it to `None`; a non-zero clean
// exit N -> `N` on Windows but `N << 8` on POSIX ("match old behavior");
// a signal S -> `-(S << 8)`-ish on POSIX (kept as the raw negative here).
// `pclose` itself failing -> -1 with `errno` set.
inline int64_t pclose_(int64_t handle) {
#if defined(NATPY_OS_NO_CHILD_PROCESSES)
    (void)handle;
    errno = ENOSYS;
    return -1;
#elif defined(_WIN32)
    return static_cast<int64_t>(::_pclose(reinterpret_cast<std::FILE*>(handle)));
#else
    int rc = ::pclose(reinterpret_cast<std::FILE*>(handle));
    if (rc == -1) return -1;
    if (WIFEXITED(rc)) return static_cast<int64_t>(WEXITSTATUS(rc)) << 8;
    if (WIFSIGNALED(rc)) return -(static_cast<int64_t>(WTERMSIG(rc)));
    return static_cast<int64_t>(rc);
#endif
}

}  // namespace os
}  // namespace rt
}  // namespace NatPy
