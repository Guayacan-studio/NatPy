"""os -- a scoped subset (docs/05-stdlib/modules.md).

A deliberately bounded slice of CPython's `os`. Included: `os.path` (a
real nested module), `os.fspath` / `os.PathLike`, `listdir`, the path
constants (`sep`/`curdir`/`name`/...), plus the layers below. Out of
scope: `os.system`, `os.access`, `os.dup`/`dup2`, `os.fork`/`exec*`/
`spawn*`/`wait*`, `os.symlink`, and the rest.

**Environment / process identity** (all real CPython `os` names, behavior
matched):
- ``environ`` -- a `_Environ` mapping that is a **snapshot** of the
  process environment taken at program start, exactly like CPython's.
  `[]=` / `del` update both the snapshot and the real environment;
  reads never touch the live environment.
- ``getenv(key, default=None) -> str | None`` -- reads the snapshot
  (`environ.get`).
- ``putenv(key, value)`` / ``unsetenv(key)`` -- bare C calls that change
  the real environment but NOT the `environ` snapshot, exactly like
  CPython (so `os.getenv` won't see them until ``reload_environ()``).
- ``reload_environ()`` -- rebuild the snapshot from the live environment
  (CPython 3.14).
- ``getcwd() -> str``, ``chdir(path)``, ``getpid() -> int``.
- One `_Environ` deviation: `str` keys, case-sensitive on every platform
  (CPython upper-cases keys on Windows).

**File-descriptor layer** (bytes-based): ``open`` (fd-returning, NOT the
builtin), ``close``, ``closerange``, ``pipe() -> tuple[int, int]``,
``read(fd, n) -> bytes``, ``write(fd, data: bytes) -> int``, ``fsync``,
plus the ``O_RDONLY``/``O_WRONLY``/``O_RDWR``/``O_CREAT``/``O_EXCL``/
``O_TRUNC``/``O_APPEND`` flags and ``O_BINARY`` (0 on POSIX). These flag
constants are `<fcntl.h>` macros captured away from the header, so consumer
code must ``from os import O_WRONLY, ...`` -- ``import os; os.O_WRONLY``
re-expands the macro in the consumer TU and fails to compile (same
constraint `io`'s ``SEEK_*`` already has).

**Filesystem namespace**: ``mkdir``, ``makedirs``, ``rmdir``,
``removedirs``, ``remove``/``unlink``, ``rename``, ``renames``,
``replace``, ``sync``. Internal `_dirname`/`_join` are `/`-only (no
`os.path`, no Windows `\\`/drive-letter handling). ``rename`` keeps
CPython's own POSIX-replaces / Windows-raises split for an existing
destination -- use ``replace`` for a portable atomic overwrite.

**Metadata / traversal**: ``stat``/``lstat`` -> ``stat_result`` (a
portable 13-field subset: `st_mode`/`st_ino`/`st_dev`/`st_nlink`/`st_uid`/
`st_gid`/`st_size` ints + sub-second `st_atime`/`st_mtime`/`st_ctime`
floats computed the CPython way + `st_{a,m,c}time_ns` int companions;
`st_uid`/`st_gid` are 0 on Windows; no tuple indexing), ``scandir(path=
".") -> Iterator[DirEntry]`` (a real lazy generator, but NOT a context
manager -- abandoning it leaks the directory handle), ``walk`` (returns a
fully-materialized `list[tuple[str, list[str], list[str]]]`, not a lazy
generator, because a `tuple`-yielding generator miscompiles -- parallel to
`itertools.groupby`; `onerror` is accepted but ignored), ``utime``
(nanosecond on POSIX / 100-ns on Windows -- round-trips through
`stat().st_mtime`), ``readlink`` (a stub raising `OSError` on Windows).
``fwalk`` is omitted: it is `dir_fd`-based and NatPy exposes no `dir_fd=`.

**Process control**: ``kill(pid, sig)`` (POSIX signals; on Windows every
`sig` including 0 is `TerminateProcess(handle, sig)` -- CPython's own
behavior, so `kill(pid, 0)` is fatal on Windows), ``popen(cmd, mode="r")
-> _PopenStream`` (`.read`/`.readline`/`.write`/`.close`; universal-newline
text; `close()` returns the CPython-encoded exit status -- `None` for 0,
`N<<8` on POSIX / `N` on Windows for a clean exit N). On the Xbox consoles
(`xbox-one`, `xbox-series`) there are no child processes and no CRT pipes:
``popen`` and ``pipe`` raise ``OSError`` (``ENOSYS``). Signal *numbers*
are not here (CPython's `os` has none) -- use `signal.SIGTERM` etc.

All platform-specific C entry points live in
`runtime/include/natpy_rt/os_native.h` behind one `#ifdef` (same shape as
`io_native.h`); this module only ever touches raw `char*`/`int`/`double`
through that header, never a Python-visible OS handle. Anything needing
buffered/stream I/O still uses the `io` module's stream classes.
"""
from __future__ import annotations

from typing import Iterator, MutableMapping, overload

from builtins import _PathLike as PathLike
from natpy import __cpp_include__, __emit_cpp__, __noexcept__


# `<fcntl.h>`: O_* are macros that would rewrite this module's own
# same-named module-level constants, which lower to `extern int64_t
# O_RDONLY;` in this module's HEADER. The header gets the push/undef/pop
# bracket regardless of `cpp_only` (emit_header.cpp emits it for every
# spec with captures), so the include itself stays out of every consumer.
__cpp_include__(
    "<fcntl.h>",
    # Undef-only (value None -> no generated value-accessor): the bracket
    # still strips each `O_*` macro so this module's own `extern int64_t
    # O_RDONLY;`-shaped header declaration can exist, but the VALUES come
    # from os_native.h's `c_o_*()` accessors. MSVC's `<fcntl.h>` defines
    # only the `_O_*` spellings (no `_CRT_DECLARE_NONSTDC_NAMES` here), so
    # a `return static_cast<int64_t>(O_RDONLY)` accessor over the bare
    # name is a hard compile error there -- `c_o_*()` tries both
    # spellings (same shape as `c_o_binary`/`c_sigkill`).
    undef_capture={
        "O_RDONLY": None, "O_WRONLY": None, "O_RDWR": None, "O_CREAT": None,
        "O_EXCL": None, "O_TRUNC": None, "O_APPEND": None, "O_BINARY": None,
    },
)
# `<sys/stat.h>`: st_atime/st_mtime/st_ctime are object-like macros on
# macOS and glibc that would rewrite `stat_result`'s field declarations
# (Group C). Undef-only -- every `struct stat` field read lives in
# os_native.h where the macros are still live.
__cpp_include__(
    "<sys/stat.h>",
    undef_capture={"st_atime": None, "st_mtime": None, "st_ctime": None},
)
__cpp_include__("<cerrno>", undef_capture={"errno": int, "ENOENT": int,
                                            "EACCES": int, "EEXIST": int})
__cpp_include__("<cstring>")
__cpp_include__("<natpy_rt/os_native.h>")


# --- fd-layer flag constants -------------------------------------------- #
# Real CPython `os.O_*`. The `<fcntl.h>` macros are undef-captured above
# so these bare names can be real module-level ints; every value comes
# through os_native.h's `c_o_*()` accessors (which try both the POSIX
# `O_RDONLY` and the MSVC `_O_RDONLY` spellings). Signal numbers are NOT
# here -- CPython's `os` module exposes none; use `signal.SIGTERM` etc.
O_RDONLY: int = __emit_cpp__[int]("NatPy::rt::os::c_o_rdonly()")
O_WRONLY: int = __emit_cpp__[int]("NatPy::rt::os::c_o_wronly()")
O_RDWR:   int = __emit_cpp__[int]("NatPy::rt::os::c_o_rdwr()")
O_CREAT:  int = __emit_cpp__[int]("NatPy::rt::os::c_o_creat()")
O_EXCL:   int = __emit_cpp__[int]("NatPy::rt::os::c_o_excl()")
O_TRUNC:  int = __emit_cpp__[int]("NatPy::rt::os::c_o_trunc()")
O_APPEND: int = __emit_cpp__[int]("NatPy::rt::os::c_o_append()")
O_BINARY: int = __emit_cpp__[int]("NatPy::rt::os::c_o_binary()")


# --- path constants (real CPython `os` names, POSIX values) ----------- #
# CPython re-exports these from `os.path`; NatPy keeps them here too so
# `os.sep` / `os.curdir` / ... resolve without importing `os.path`.
sep: str = "/"
altsep: str | None = None
extsep: str = "."
curdir: str = "."
pardir: str = ".."
defpath: str = "/bin:/usr/bin"
name: str = "posix"

# The three constants that follow the host rather than NatPy's POSIX path model: the line terminator
# text streams write, the `PATH` separator and the null device (`os.path` re-exports the same values).
linesep: str = __emit_cpp__[str]("""
[&]() -> NatPy::rt::Ref<str> {
#ifdef _WIN32
    return NatPy::rt::natpy_make_ref<str>(std::string("\\r\\n"));
#else
    return NatPy::rt::natpy_make_ref<str>(std::string("\\n"));
#endif
}()
""")
pathsep: str = __emit_cpp__[str]("""
[&]() -> NatPy::rt::Ref<str> {
#ifdef _WIN32
    return NatPy::rt::natpy_make_ref<str>(std::string(";"));
#else
    return NatPy::rt::natpy_make_ref<str>(std::string(":"));
#endif
}()
""")
devnull: str = __emit_cpp__[str]("""
[&]() -> NatPy::rt::Ref<str> {
#ifdef _WIN32
    return NatPy::rt::natpy_make_ref<str>(std::string("nul"));
#else
    return NatPy::rt::natpy_make_ref<str>(std::string("/dev/null"));
#endif
}()
""")


# --- the os.PathLike protocol --------------------------------------------- #

def fspath(path: PathLike) -> str:
    """Return the string path representation of *path*. `str` returns
    itself; any object implementing `__fspath__` is converted through it.
    Mirrors CPython's `os.fspath` (str/bytes -> unchanged; PathLike ->
    `__fspath__()`), minus the `bytes` branch NatPy's `os` never uses."""
    return path.__fspath__()


# --- raw C entry points --------------------------------------------------- #

@__noexcept__
def _c_putenv(key: str, value: str) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::putenv_(key->c_str(), value->c_str()))"
    )


@__noexcept__
def _c_unset_env(key: str) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::unsetenv_(key->c_str()))"
    )


@__noexcept__
def _c_getcwd() -> str:
    # A working directory is never legitimately the empty string (it is at
    # least "/" or a drive root), so callers treat "" as the failure
    # signal and route it through `_raise_errno`.
    return __emit_cpp__[str]("""
    [&]() -> NatPy::rt::Ref<str> {
        char __b[4096];
        const bool __ok = (NatPy::rt::os::getcwd_(__b, sizeof(__b)) == 0);
        return NatPy::rt::natpy_make_ref<str>(__ok ? std::string(__b) : std::string());
    }()
    """)


@__noexcept__
def _c_chdir(path: str) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::chdir_(path->c_str()))"
    )


@__noexcept__
def _c_errno() -> int:
    return __emit_cpp__[int]("NatPy::rt::os::last_errno()")


@__noexcept__
def _c_strerror(err: int) -> str:
    return __emit_cpp__[str](
        "NatPy::rt::natpy_make_ref<str>(std::string(std::strerror(static_cast<int>(err))))"
    )


@__noexcept__
def _c_enoent() -> int:
    return __emit_cpp__[int]("NatPy::rt::os::c_enoent()")


@__noexcept__
def _c_eacces() -> int:
    return __emit_cpp__[int]("NatPy::rt::os::c_eacces()")


@__noexcept__
def _c_enotdir() -> int:
    return __emit_cpp__[int]("NatPy::rt::os::c_enotdir()")


@__noexcept__
def _c_eexist() -> int:
    return __emit_cpp__[int]("NatPy::rt::os::c_eexist()")


@__noexcept__
def _c_env_count() -> int:
    return __emit_cpp__[int](
        "[&]() -> int64_t {"
        "  int64_t n = 0;"
        "  for (char** e = NatPy::rt::os::environ_block(); e && *e; ++e) ++n;"
        "  return n;"
        "}()"
    )


@__noexcept__
def _c_env_key_at(index: int) -> str:
    return __emit_cpp__[str](
        "[&]() -> NatPy::rt::Ref<str> {"
        "  char** e = NatPy::rt::os::environ_block();"
        "  int64_t k = 0;"
        "  for (; e && *e && k < index; ++e) ++k;"
        "  if (!e || !*e) return NatPy::rt::natpy_make_ref<str>(std::string());"
        "  const char* eq = std::strchr(*e, '=');"
        "  size_t klen = eq ? static_cast<size_t>(eq - *e) : std::strlen(*e);"
        "  return NatPy::rt::natpy_make_ref<str>(std::string(*e, klen));"
        "}()"
    )


@__noexcept__
def _c_env_value_at(index: int) -> str:
    # The text after the first '=' of `environ_block()[index]` ("" if the
    # entry has no '='). Paired with `_c_env_key_at` to seed the snapshot.
    return __emit_cpp__[str](
        "[&]() -> NatPy::rt::Ref<str> {"
        "  char** e = NatPy::rt::os::environ_block();"
        "  int64_t k = 0;"
        "  for (; e && *e && k < index; ++e) ++k;"
        "  if (!e || !*e) return NatPy::rt::natpy_make_ref<str>(std::string());"
        "  const char* eq = std::strchr(*e, '=');"
        "  return NatPy::rt::natpy_make_ref<str>(std::string(eq ? eq + 1 : \"\"));"
        "}()"
    )


# --- errno -> OSError classification ------------------------------------- #

def _raise_errno(path: str) -> None:
    """Raises the `OSError` subclass matching the just-failed call's
    `errno`, through the same structured `(errno, strerror, filename)`
    constructor `io.py` uses -- `.errno`/`.strerror`/`.filename` are real
    attributes and `str(e)` renders CPython's `"[Errno N] reason: 'path'"`
    shape. `reason` is `strerror`-sourced (platform/locale-dependent), so
    a differential fixture asserts the type, never the message verbatim.
    """
    err: int = _c_errno()
    reason: str = _c_strerror(err)
    if err == _c_enoent():
        raise FileNotFoundError(err, reason, path)
    if err == _c_eacces():
        raise PermissionError(err, reason, path)
    if err == _c_eexist():
        raise FileExistsError(err, reason, path)
    notdir: int = _c_enotdir()
    if notdir >= 0 and err == notdir:
        raise NotADirectoryError(err, reason, path)
    raise OSError(err, reason, path)


# --- public surface ---------------------------------------------------- #

# typeshed's shape: a `str` default makes the result a `str`.
@overload
def getenv(key: str, default: str) -> str: ...
@overload
def getenv(key: str, default: str | None = ...) -> str | None: ...
def getenv(key: str, default: str | None = None) -> str | None:
    """Return the value of environment variable *key*, or *default* (which
    itself defaults to ``None``) when it is unset. Matches CPython
    exactly: this reads `os.environ` -- the startup snapshot -- so a bare
    `os.putenv`/`os.unsetenv` done afterwards is NOT reflected here (call
    `os.reload_environ()` for that)."""
    return environ.get(key, default)


def putenv(key: str, value: str) -> None:
    """Set the environment variable *key* to *value* in the real process
    environment, overwriting. Matches CPython's ``os.putenv`` exactly: it
    is a bare C `setenv`/`_putenv_s` call and does **not** update
    `os.environ`, so `os.getenv`/`os.environ` (the snapshot) do not see it
    until `os.reload_environ()`. Child processes do see it. Prefer
    `os.environ[key] = value`, which updates both. Raises `OSError` on a
    genuine failure."""
    if _c_putenv(key, value) != 0:
        _raise_errno(key)


def unsetenv(key: str) -> None:
    """Remove *key* from the real process environment (a no-op if already
    unset). Matches CPython's ``os.unsetenv`` -- a bare C call that does
    **not** update `os.environ`. Prefer `del os.environ[key]`. Raises
    `OSError` on a genuine failure."""
    if _c_unset_env(key) != 0:
        _raise_errno(key)


def chdir(path: PathLike) -> None:
    """Change the process working directory to *path*. Raises the matching
    `OSError` subclass (`FileNotFoundError`, `NotADirectoryError`,
    `PermissionError`, ...) on failure, like CPython."""
    p: str = fspath(path)
    if _c_chdir(p) != 0:
        _raise_errno(p)


def getcwd() -> str:
    """Return the current working directory as a string. Matches CPython.

    Deviation -- a path longer than 4095 bytes raises `OSError` (`ERANGE`)
    rather than being returned; CPython grows its buffer without limit.
    """
    cwd: str = _c_getcwd()
    if len(cwd) == 0:
        _raise_errno("")
    return cwd


@__noexcept__
def getpid() -> int:
    """Return the current process id. Matches CPython."""
    return __emit_cpp__[int]("NatPy::rt::os::getpid_()")


def _build_env_snapshot() -> dict[str, str]:
    """A fresh `dict` mirroring the live process environment -- CPython's
    `convertenviron()` (`Modules/posixmodule.c`). On a duplicate key the
    FIRST wins, matching CPython's `PyDict_SetDefault`."""
    d: dict[str, str] = {}
    n: int = _c_env_count()
    i: int = 0
    while i < n:
        k: str = _c_env_key_at(i)
        if k != "":
            if k not in d:
                d[k] = _c_env_value_at(i)
        i += 1
    return d


class _Environ(MutableMapping[str, str]):
    """A snapshot of the process environment, taken at program start --
    the type of ``os.environ`` (CPython's `os.environ`, `Lib/os.py`).

    Reads never touch the live environment. `__setitem__` / `__delitem__`
    update BOTH this snapshot AND the real environment
    (`putenv`/`unsetenv`), exactly like CPython. After a bare
    `os.putenv`/`os.unsetenv` call this snapshot is stale until
    `os.reload_environ()`.

    Deviation: keys are `str` and case-sensitive on every platform;
    CPython upper-cases them on Windows. A `kind=case` fixture must use an
    already-upper-case variable name to be Windows-safe.

    A real `MutableMapping[str, str]`, as in CPython: it goes wherever a
    `Mapping[str, str]` is expected, and `get` is `Mapping.get` -- `str` when
    given a `str` default. `for k in os.environ` dispatches through the
    generator adapter the compiler synthesizes over a `yield`-based
    `__iter__`.
    """

    _data: dict[str, str]

    def __init__(self) -> None:
        self._data = _build_env_snapshot()

    def __getitem__(self, key: str) -> str:
        if key not in self._data:
            raise KeyError(key)
        return self._data[key]

    def __setitem__(self, key: str, value: str) -> None:
        # CPython order: real environment first, then the snapshot.
        putenv(key, value)
        self._data[key] = value

    def __delitem__(self, key: str) -> None:
        # CPython calls unsetenv unconditionally, BEFORE the KeyError.
        unsetenv(key)
        if key not in self._data:
            raise KeyError(key)
        del self._data[key]

    def __contains__(self, key: object) -> bool:
        return key in self._data

    def __len__(self) -> int:
        return len(self._data)

    def __iter__(self) -> Iterator[str]:
        for k in self._data.keys():
            yield k

    def keys(self) -> Iterator[str]:
        return self._data.keys()

    def values(self) -> Iterator[str]:
        return self._data.values()

    def items(self) -> Iterator[tuple[str, str]]:
        return self._data.items()


environ: _Environ = _Environ()


def reload_environ() -> None:
    """Rebuild `os.environ` from the live process environment -- CPython
    3.14's `os.reload_environ` (`Lib/os.py`). Call after a bare
    `os.putenv`/`os.unsetenv` to re-sync the snapshot."""
    environ._data = _build_env_snapshot()


# ===================================================================== #
# File-descriptor layer + process control                              #
# ===================================================================== #
#
# Real CPython `os` shapes, minus the `dir_fd=` / `**kwargs` keyword
# surface. All platform glue lives in `natpy_rt/os_native.h`; this module
# only ever moves raw `int`/`char*`/byte buffers across that boundary,
# exactly like the environment/chdir helpers above. `errno` -> `OSError`
# subclass classification reuses `_raise_errno`.


@__noexcept__
def _c_close_noerr(fd: int) -> None:
    """Close *fd*, discarding any error -- CPython's `os.closerange`
    ignore-errors contract."""
    __emit_cpp__("(void)NatPy::rt::os::close_(fd);")


@__noexcept__
def _c_einval() -> int:
    return __emit_cpp__[int]("NatPy::rt::os::c_einval()")


@__noexcept__
def _c_set_errno(v: int) -> None:
    __emit_cpp__("NatPy::rt::os::set_errno(v);")


# --- fd layer ---------------------------------------------------------- #

def open(path: PathLike, flags: int, mode: int = 0o777) -> int:
    """Open *path* and return a new file descriptor. Raises the matching
    `OSError` subclass on failure, like CPython. (`open` shadows the
    builtin inside this module; os.py never calls the builtin.)"""
    p: str = fspath(path)
    fd: int = __emit_cpp__[int](
        "NatPy::rt::os::open_(p->c_str(), flags, mode)"
    )
    if fd == -1:
        _raise_errno(p)
    return fd


def close(fd: int) -> None:
    """Close file descriptor *fd*. Raises `OSError` on failure."""
    if __emit_cpp__[int]("static_cast<int64_t>(NatPy::rt::os::close_(fd))") != 0:
        _raise_errno("")


def closerange(fd_low: int, fd_high: int) -> None:
    """Close every fd in ``range(fd_low, fd_high)``, ignoring errors --
    matches CPython's contract exactly."""
    fd: int = fd_low
    while fd < fd_high:
        _c_close_noerr(fd)
        fd += 1


class _FdPair:
    r: int
    w: int

    def __init__(self) -> None:
        self.r = 0
        self.w = 0


@__noexcept__
def _c_pipe(p: _FdPair) -> bool:
    return __emit_cpp__[bool]("""
    [&]() -> bool {
        int64_t __r = 0, __w = 0;
        if (NatPy::rt::os::pipe_(&__r, &__w) != 0) return false;
        p->r = __r; p->w = __w;
        return true;
    }()
    """)


def pipe() -> tuple[int, int]:
    """Create a pipe; return ``(read_fd, write_fd)``. A plain tuple, not a
    generator. Raises `OSError` on failure."""
    p: _FdPair = _FdPair()
    if not _c_pipe(p):
        _raise_errno("")
    return (p.r, p.w)


def read(fd: int, n: int) -> bytes:
    """Read at most *n* bytes from *fd*. Returns ``b""`` at EOF. Raises
    `OSError` on a real read error."""
    out: bytearray = bytearray()
    if n < 0:
        _c_set_errno(_c_einval())
        _raise_errno("")
    if n == 0:
        return bytes(out)
    failed: bool = False
    __emit_cpp__("""
    {
        std::vector<uint8_t> __buf(static_cast<size_t>(n));
        int64_t __got = __buf.empty() ? 0 : NatPy::rt::os::read_(
            fd, __buf.data(), static_cast<int64_t>(__buf.size()));
        if (__got < 0) {
            failed = true;
        } else {
            for (int64_t __i = 0; __i < __got; ++__i)
                out->append(static_cast<int64_t>(__buf[__i]));
        }
    }
    """)
    if failed:
        _raise_errno("")
    return bytes(out)


def write(fd: int, data: bytes) -> int:
    """Write *data* to *fd*; return the number of bytes written. Raises
    `OSError` on failure."""
    if len(data) == 0:
        return 0
    n: int = __emit_cpp__[int](
        "NatPy::rt::os::write_(fd, &*data->begin(), "
        "static_cast<int64_t>(data->len()))"
    )
    if n < 0:
        _raise_errno("")
    return n


def fsync(fd: int) -> None:
    """Force a write of *fd* to disk. Raises `OSError` on failure."""
    if __emit_cpp__[int]("static_cast<int64_t>(NatPy::rt::os::fsync_(fd))") != 0:
        _raise_errno("")


# --- process control ------------------------------------------------- #

def kill(pid: int, sig: int) -> None:
    """Send signal *sig* to process *pid*. Raises `OSError` on failure.

    ``sig == 0`` is the POSIX existence probe (no signal delivered). On
    Windows there are no signals: every *sig*, 0 included, becomes
    `TerminateProcess(handle, sig)` -- CPython's own behavior -- so
    `os.kill(pid, 0)` is FATAL there, not a probe. Guard platform-
    sensitive callers with `platform.system()`."""
    if __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::kill_(pid, sig))"
    ) == -1:
        _raise_errno("")


@__noexcept__
def _c_popen(cmd: str, mode: str) -> int:
    return __emit_cpp__[int](
        "NatPy::rt::os::popen_(cmd->c_str(), mode->c_str())"
    )


@__noexcept__
def _c_pclose(fp: int) -> int:
    return __emit_cpp__[int]("NatPy::rt::os::pclose_(fp)")


def _bytes_to_text(ba: bytearray) -> str:
    """Decode the child's output as UTF-8, with universal-newline translation: a `\\r` immediately before a `\\n`
    is dropped, so Windows `\\r\\n` shell output reads back as `\\n` like CPython's text-mode `os.popen`."""
    kept: bytearray = bytearray()
    i: int = 0
    n: int = len(ba)
    while i < n:
        b: int = ba[i]
        if b == 13 and i + 1 < n and ba[i + 1] == 10:
            i += 1
            continue
        kept.append(b)
        i += 1
    return bytes(kept).decode("utf-8")


class _PopenStream:
    """The object `os.popen` returns -- a thin text wrapper over the child
    process's pipe (`FILE*` carried as an `int`, io.py's `_c_fopen`
    convention); its output is decoded as UTF-8.

    Windows note: `_popen` works only from a console application; NatPy
    emits console EXEs, so every current consumer is fine.
    """

    _fp: int          # FILE* as int64_t, 0 once closed
    _mode: str

    def __init__(self, fp: int, mode: str) -> None:
        self._fp = fp
        self._mode = mode

    def _drain(self) -> bytearray:
        fp: int = self._fp
        out: bytearray = bytearray()
        __emit_cpp__("""
        {
            std::FILE* __f = reinterpret_cast<std::FILE*>(fp);
            if (__f != nullptr) {
                unsigned char __buf[4096];
                size_t __got = 0;
                while ((__got = std::fread(__buf, 1, sizeof(__buf), __f)) > 0) {
                    for (size_t __i = 0; __i < __got; ++__i)
                        out->append(static_cast<int64_t>(__buf[__i]));
                }
            }
        }
        """)
        return out

    def read(self) -> str:
        """Read the child's output to EOF, with universal-newline
        translation (`\\r\\n` -> `\\n`), matching CPython's text-mode
        `os.popen`."""
        return _bytes_to_text(self._drain())

    def readline(self) -> str:
        """Read one line (including the trailing ``\\n``); ``""`` at EOF."""
        fp: int = self._fp
        out: bytearray = bytearray()
        __emit_cpp__("""
        {
            std::FILE* __f = reinterpret_cast<std::FILE*>(fp);
            if (__f != nullptr) {
                int __c = 0;
                while ((__c = std::fgetc(__f)) != EOF) {
                    out->append(static_cast<int64_t>(__c));
                    if (__c == '\\n') break;
                }
            }
        }
        """)
        return _bytes_to_text(out)

    def write(self, s: str) -> int:
        """Write *s* to the child's stdin; return the byte count written."""
        fp: int = self._fp
        return __emit_cpp__[int]("""
        [&]() -> int64_t {
            int64_t __n = static_cast<int64_t>(s->nbytes());
            if (__n == 0) return 0;
            return static_cast<int64_t>(std::fwrite(
                s->c_str(), 1, static_cast<size_t>(__n),
                reinterpret_cast<std::FILE*>(fp)));
        }()
        """)

    def close(self) -> int | None:
        """Close the stream. Returns ``None`` if the child exited 0, else
        the exit status (CPython's `os.popen(...).close()` contract)."""
        if self._fp == 0:
            return None
        status: int = _c_pclose(self._fp)
        self._fp = 0
        if status == -1:
            _raise_errno("")
        if status == 0:
            return None
        return status


def popen(cmd: str, mode: str = "r") -> _PopenStream:
    """Run *cmd* in a subshell; return a `_PopenStream` connected to its
    stdout (``mode="r"``) or stdin (``mode="w"``). Raises `OSError` if the
    pipe cannot be opened."""
    fp: int = _c_popen(cmd, mode)
    if fp == 0:
        _raise_errno("")
    return _PopenStream(fp, mode)


# ===================================================================== #
# Filesystem namespace                                                  #
# ===================================================================== #
#
# Real CPython `os` shapes, minus `dir_fd=` / `**kwargs`. Paths are `str`
# only. `makedirs` / `removedirs` / `renames` are ported from CPython's
# own `Lib/os.py` (3.14) -- same recursion structure, same set of trailing
# errors swallowed. errno failures route through `_raise_errno` (Group A).


# --- internal path helpers -------------------------------------------- #
# These are `/`-only: they do NOT handle a Windows `\` separator or drive
# letters. A deliberate deviation matching this module's narrow scope --
# there is no `os.path` here, and every consumer feeds POSIX-style paths.

def _dirname(p: str) -> str:
    """Everything before the last ``/`` in *p*; ``""`` if there is none."""
    i: int = p.rfind("/")
    if i < 0:
        return ""
    return p[:i]


def _join(a: str, b: str) -> str:
    """``a`` + ``/`` + ``b``; just ``b`` if ``a`` is ``""``; no doubled
    ``/`` if ``a`` already ends with one."""
    if a == "":
        return b
    if a.endswith("/"):
        return a + b
    return a + "/" + b


# --- raw C entry points --------------------------------------------------- #

@__noexcept__
def _c_mkdir(path: str, mode: int) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::mkdir_(path->c_str(), mode))"
    )


@__noexcept__
def _c_rmdir(path: str) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::rmdir_(path->c_str()))"
    )


@__noexcept__
def _c_unlink(path: str) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::unlink_(path->c_str()))"
    )


@__noexcept__
def _c_rename(src: str, dst: str) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::rename_(src->c_str(), dst->c_str()))"
    )


@__noexcept__
def _c_replace(src: str, dst: str) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::replace_(src->c_str(), dst->c_str()))"
    )


# --- directory creation / removal ----------------------------------------- #

def mkdir(path: PathLike, mode: int = 0o777) -> None:
    """Create directory *path*. Raises the matching `OSError` subclass on
    failure, like CPython. (*mode* is ignored on Windows.)"""
    p: str = fspath(path)
    if _c_mkdir(p, mode) != 0:
        _raise_errno(p)


def makedirs(path: PathLike, mode: int = 0o777, exist_ok: bool = False) -> None:
    """Recursive `mkdir` -- create *path* and every missing parent. Ported
    from CPython `Lib/os.py`."""
    p: str = fspath(path)
    head: str = _dirname(p)
    # CPython guards the recursion with `head and tail and not
    # path.exists(head)`; with no `stat` yet we just recurse whenever the
    # head is non-empty and swallow the FileExistsError a present parent
    # would raise (CPython swallows the same race).
    if head != "":
        try:
            makedirs(head, mode, True)
        except FileExistsError:
            pass
    try:
        mkdir(p, mode)
    except FileExistsError:
        # NOTE: CPython additionally requires `path.isdir(name)` before
        # swallowing; deferred until `stat` lands (Group C). For now
        # `exist_ok` swallows FileExistsError unconditionally.
        if not exist_ok:
            raise


def rmdir(path: PathLike) -> None:
    """Remove directory *path*. Raises the matching `OSError` subclass on
    failure, like CPython."""
    p: str = fspath(path)
    if _c_rmdir(p) != 0:
        _raise_errno(p)


def removedirs(path: PathLike) -> None:
    """Recursive `rmdir` -- remove *path*, then prune now-empty parents
    right-to-left. Ported from CPython `Lib/os.py`: the leaf `rmdir` can
    raise; every parent-pruning `OSError` is swallowed (a non-empty
    parent just stops the walk)."""
    p: str = fspath(path)
    rmdir(p)
    head: str = _dirname(p)
    while head != "":
        try:
            rmdir(head)
        except OSError:
            break
        head = _dirname(head)


# --- file removal / rename ---------------------------------------------- #

def remove(path: PathLike) -> None:
    """Remove (delete) the file *path*. Raises the matching `OSError`
    subclass on failure, like CPython."""
    p: str = fspath(path)
    if _c_unlink(p) != 0:
        _raise_errno(p)


def unlink(path: PathLike) -> None:
    """Remove (delete) the file *path* -- CPython's second name for
    `remove`, identical behavior."""
    remove(path)


def rename(src: PathLike, dst: PathLike) -> None:
    """Rename *src* to *dst*. Raises the matching `OSError` subclass on
    failure.

    POSIX silently replaces an existing *dst*; Windows raises. That split
    is CPython's own (`posixmodule.c` `internal_rename` passes no
    `MOVEFILE_REPLACE_EXISTING`) and is reproduced here, not papered
    over -- use `replace` for a portable atomic overwrite."""
    s: str = fspath(src)
    d: str = fspath(dst)
    if _c_rename(s, d) != 0:
        _raise_errno(d)


def renames(old: PathLike, new: PathLike) -> None:
    """Recursive `rename` -- create any missing parent of *new* first,
    then prune now-empty parents of *old* afterwards. Ported from CPython
    `Lib/os.py` (the trailing `removedirs` `OSError` is swallowed)."""
    o: str = fspath(old)
    n: str = fspath(new)
    head: str = _dirname(n)
    # CPython: `if head and tail and not path.exists(head): makedirs(head)`
    # -- approximated with `exist_ok=True` since there is no `path.exists`.
    if head != "":
        makedirs(head, 0o777, True)
    rename(o, n)
    head = _dirname(o)
    if head != "":
        try:
            removedirs(head)
        except OSError:
            pass


def replace(src: PathLike, dst: PathLike) -> None:
    """Rename *src* to *dst*, atomically replacing an existing *dst* on
    both platforms (`posixmodule.c` passes `MOVEFILE_REPLACE_EXISTING`) --
    the reason it is a separate name from `rename`. Raises the matching
    `OSError` subclass on failure."""
    s: str = fspath(src)
    d: str = fspath(dst)
    if _c_replace(s, d) != 0:
        _raise_errno(d)


# --- whole-system flush ----------------------------------------------- #

@__noexcept__
def sync() -> None:
    """Force a write of everything buffered to disk. Always succeeds.

    No-op on Windows -- there is no documented whole-system flush call
    there (only privileged per-volume `FlushFileBuffers`), a documented
    gap."""
    __emit_cpp__("NatPy::rt::os::sync_();")


# ===================================================================== #
# Metadata + directory traversal                                        #
# ===================================================================== #
#
# Real CPython `os` shapes for `stat`/`lstat`/`scandir`/`DirEntry`/`walk`/
# `utime`/`readlink`, minus `dir_fd=` / `follow_symlinks=` / `**kwargs`.
# Every `struct stat` / `readdir` / `utime` / `readlink` field read lives
# in `natpy_rt/os_native.h` (RULE 1 of that header: the `st_*time` macros
# are undef-captured on the Python side, so no `__emit_cpp__` text here
# may read `sb.st_mtime` directly). errno failures route through
# `_raise_errno` (Group A). Path helpers `_dirname` / `_join` (Group B)
# are reused, not redefined.


class stat_result:
    """The object `os.stat` / `os.lstat` return -- a portable 13-field
    subset of CPython's `os.stat_result`.

    Deviations from CPython, all deliberate:

    * Only the 13 fields below. No `st_blocks` / `st_blksize` /
      `st_rdev` / `st_flags`.
    * `st_uid` / `st_gid` are always `0` on Windows (`_stat64` does not
      report them).
    * Not a tuple / sequence: no `st[0]` indexing, no unpacking.
    * `st_atime` / `st_mtime` / `st_ctime` are sub-second `float`s
      computed the CPython way (`sec + 1e-9*nsec`, from `utimensat`-grade
      `struct timespec` on POSIX / 100-ns `FILETIME` on Windows), so a
      round trip through `os.utime` matches CPython to well within a
      microsecond -- but a `kind=case` fixture should still assert
      `abs(st_mtime - t) < 1e-6` (double ULP at epoch ~1.7e9 is ~2e-7),
      or, for an exact check, use the integer `st_mtime_ns`.
    * On Windows `st_ctime` / `st_ctime_ns` is the file **creation** time
      (matching CPython's `win32_xstat`), not the inode-change time.
    """

    st_mode: int
    st_ino: int
    st_dev: int
    st_nlink: int
    st_uid: int
    st_gid: int
    st_size: int
    st_atime: float
    st_mtime: float
    st_ctime: float
    st_atime_ns: int
    st_mtime_ns: int
    st_ctime_ns: int

    def __init__(self) -> None:
        self.st_mode = 0
        self.st_ino = 0
        self.st_dev = 0
        self.st_nlink = 0
        self.st_uid = 0
        self.st_gid = 0
        self.st_size = 0
        self.st_atime = 0.0
        self.st_mtime = 0.0
        self.st_ctime = 0.0
        self.st_atime_ns = 0
        self.st_mtime_ns = 0
        self.st_ctime_ns = 0


@__noexcept__
def _c_stat_fill(r: stat_result, path: str, follow: bool) -> int:
    return __emit_cpp__[int]("""
    [&]() -> int64_t {
        int64_t mode=0, ino=0, dev=0, nlink=0, uid=0, gid=0, size=0;
        double at=0.0, mt=0.0, ct=0.0;
        int64_t at_ns=0, mt_ns=0, ct_ns=0;
        if (NatPy::rt::os::stat_fill(path->c_str(), follow ? 1 : 0,
                &mode,&ino,&dev,&nlink,&uid,&gid,&size,&at,&mt,&ct,
                &at_ns,&mt_ns,&ct_ns) != 0)
            return INT64_C(-1);
        r->st_mode=mode; r->st_ino=ino; r->st_dev=dev; r->st_nlink=nlink;
        r->st_uid=uid; r->st_gid=gid; r->st_size=size;
        r->st_atime=at; r->st_mtime=mt; r->st_ctime=ct;
        r->st_atime_ns=at_ns; r->st_mtime_ns=mt_ns; r->st_ctime_ns=ct_ns;
        return INT64_C(0);
    }()
    """)


@__noexcept__
def _is_dir_mode(mode: int) -> bool:
    return __emit_cpp__[bool]("(NatPy::rt::os::mode_isdir(mode) != 0)")


@__noexcept__
def _is_reg_mode(mode: int) -> bool:
    return __emit_cpp__[bool]("(NatPy::rt::os::mode_isreg(mode) != 0)")


@__noexcept__
def _is_lnk_mode(mode: int) -> bool:
    return __emit_cpp__[bool]("(NatPy::rt::os::mode_islnk(mode) != 0)")


def _stat_path(path: str, follow: bool) -> stat_result:
    """Shared body of `stat` / `lstat`. A free function (not a `stat`
    call) so `DirEntry`'s methods can reach it without colliding with
    `DirEntry.stat` in the generated C++."""
    r: stat_result = stat_result()
    if _c_stat_fill(r, path, follow) != 0:
        _raise_errno(path)
    return r


def stat(path: PathLike) -> stat_result:
    """Return a `stat_result` for *path*, following symlinks (CPython's
    default). Raises the matching `OSError` subclass on failure."""
    return _stat_path(fspath(path), True)


def lstat(path: PathLike) -> stat_result:
    """Like `stat`, but does not follow a terminal symlink. On Windows
    `_stat64` always follows, so `lstat` degrades to `stat` there (a
    documented gap; see `os_native.h`)."""
    return _stat_path(fspath(path), False)


class DirEntry(PathLike):
    """One entry from `os.scandir` -- CPython's `os.DirEntry` shape.

    `name` is the bare filename; `path` is `_join(scandir_arg, name)`.
    `_kind` is a cheap type hint lifted straight from the platform's
    directory record (`d_type` / `dwFileAttributes`): 0 unknown, 1 file,
    2 dir, 3 symlink. When it is 0 the `is_*` methods fall back to a
    `stat` / `lstat` call, exactly like CPython.

    No `inode()`, no `follow_symlinks=` keyword, and `stat()` always
    follows symlinks (it is just `os.stat(self.path)`).
    """

    name: str
    path: str
    _kind: int

    def __init__(self, name: str, path: str, kind: int) -> None:
        self.name = name
        self.path = path
        self._kind = kind

    def __fspath__(self) -> str:
        return self.path

    def is_dir(self) -> bool:
        if self._kind != 0:
            return self._kind == 2
        return _is_dir_mode(_stat_path(self.path, True).st_mode)

    def is_file(self) -> bool:
        if self._kind != 0:
            return self._kind == 1
        return _is_reg_mode(_stat_path(self.path, True).st_mode)

    def is_symlink(self) -> bool:
        if self._kind != 0:
            return self._kind == 3
        return _is_lnk_mode(_stat_path(self.path, False).st_mode)

    def stat(self) -> stat_result:
        return _stat_path(self.path, True)


class _DirStep:
    """Mutable carrier for one `dir_next` result (NatPy has no C-side
    tuple return). Reused by `_c_readlink` as a plain string box."""

    ok: bool
    name: str
    kind: int

    def __init__(self) -> None:
        self.ok = False
        self.name = ""
        self.kind = 0


@__noexcept__
def _c_dir_open(path: str) -> int:
    return __emit_cpp__[int]("NatPy::rt::os::dir_open(path->c_str())")


@__noexcept__
def _c_dir_next(handle: int, step: _DirStep) -> None:
    __emit_cpp__("""
    {
        char __nm[1024]; int64_t __kind = 0;
        int __rc = NatPy::rt::os::dir_next(handle, __nm, INT64_C(1024), &__kind);
        if (__rc == 1) {
            step->ok = true;
            step->name = NatPy::rt::natpy_make_ref<str>(std::string(__nm));
            step->kind = __kind;
        } else {
            step->ok = false;
        }
    }
    """)


@__noexcept__
def _c_dir_close(handle: int) -> None:
    __emit_cpp__("NatPy::rt::os::dir_close(handle);")


def scandir(path: PathLike = ".") -> Iterator[DirEntry]:
    """Lazily yield a `DirEntry` for every name in directory *path* except
    `.` and `..`. A genuine NatPy generator (`yield`), unlike `walk`.

    Deviations from CPython:

    * **Not a context manager.** There is no `with os.scandir(...) as it`
      and no `.close()`. Abandoning the generator before it is exhausted
      leaks the underlying directory handle until process exit (the same
      trade `csv.reader` makes with its file).
    * Entry names longer than 1023 bytes are truncated. `NAME_MAX` is 255
      on every mainstream filesystem, so this is unreachable in practice.
    * No `follow_symlinks=` keyword on the `is_*` methods.
    """
    p: str = fspath(path)
    handle: int = _c_dir_open(p)
    if handle == 0:
        _raise_errno(p)
    step: _DirStep = _DirStep()
    while True:
        _c_dir_next(handle, step)
        if not step.ok:
            break
        yield DirEntry(step.name, _join(p, step.name), step.kind)
    _c_dir_close(handle)


def listdir(path: PathLike = ".") -> list[str]:
    """Return a list of the bare entry names in directory *path*, excluding
    `.` and `..` (order is arbitrary, matching CPython). Built on
    `scandir`; raises the matching `OSError` subclass if *path* cannot be
    opened."""
    out: list[str] = []
    for entry in scandir(fspath(path)):
        out.append(entry.name)
    return out


# `os.fwalk` is deliberately omitted: it is the `dir_fd`-based variant of
# `walk` (CPython does not even define it on Windows), and NatPy exposes
# no `dir_fd=` on any call, so the directory fd each 4-tuple would yield
# would be inert. `walk` is the whole traversal surface here.


def _walk_rec(top: str, topdown: bool, followlinks: bool,
              out: list[tuple[str, list[str], list[str]]]) -> None:
    """Append `(dirpath, dirnames, filenames)` for *top* and its whole
    subtree to *out*, in top-down or bottom-up order per *topdown*. A
    `scandir` failure on a subdirectory is silently skipped (CPython's
    `onerror=None` default)."""
    dirs: list[str] = []
    nondirs: list[str] = []
    walk_dirs: list[str] = []
    failed: bool = False
    try:
        for entry in scandir(top):
            if entry.is_dir():
                dirs.append(entry.name)
                descend: bool = True
                if not followlinks:
                    if entry.is_symlink():
                        descend = False
                if descend:
                    walk_dirs.append(entry.path)
            else:
                nondirs.append(entry.name)
    except OSError:
        failed = True
    if failed:
        return
    if topdown:
        out.append((top, dirs, nondirs))
        for d in walk_dirs:
            _walk_rec(d, topdown, followlinks, out)
    else:
        for d in walk_dirs:
            _walk_rec(d, topdown, followlinks, out)
        out.append((top, dirs, nondirs))


def walk(top: PathLike, topdown: bool = True, onerror: object | None = None,
         followlinks: bool = False) -> list[tuple[str, list[str], list[str]]]:
    """Walk the directory tree rooted at *top*, returning a list of
    `(dirpath, dirnames, filenames)` triples -- `dirnames` the bare names
    of subdirectories in `dirpath`, `filenames` the bare names of the
    non-directory entries. Structure ported from CPython's `Lib/os.py`.

    Deviation -- **returns a fully materialized `list`, not a lazy
    generator.** A `yield` generator whose element type is `tuple[...]`
    miscompiles in NatPy (the consuming `for` loop is misread as
    destructuring a literal tuple), so the whole tree is built eagerly up
    front. Parallel to `itertools.groupby`, which likewise materializes
    its groups here rather than streaming them. A caller cannot prune the
    walk by mutating `dirnames` mid-iteration (there is no mid-iteration).

    Other deviations: `onerror` is accepted for signature compatibility
    but ignored (a `scandir` failure on a subdirectory is always silently
    skipped, CPython's `onerror=None` behavior); no `dir_fd=`; symlinked
    directories are not descended into unless `followlinks` is true.
    """
    _ = onerror  # accepted for signature-compat with CPython, ignored
    out: list[tuple[str, list[str], list[str]]] = []
    _walk_rec(fspath(top), topdown, followlinks, out)
    return out


@__noexcept__
def _c_utime(path: str, use_times: bool, atime: float, mtime: float) -> int:
    return __emit_cpp__[int](
        "static_cast<int64_t>(NatPy::rt::os::utime_(path->c_str(), "
        "use_times ? 1 : 0, atime, mtime))"
    )


def utime(path: PathLike, times: tuple[float, float] | None = None) -> None:
    """Set the access and modification times of *path*. With `times=None`
    both are set to now; otherwise *times* is `(atime, mtime)` in POSIX
    epoch seconds. Raises the matching `OSError` subclass on failure.

    Nanosecond-precise on POSIX (`utimensat`) and 100-ns-precise on
    Windows (`SetFileTime`) -- CPython's own precision on each platform --
    so `os.stat(path).st_mtime` round-trips a `times` value.
    """
    p: str = fspath(path)
    if times is not None:
        # Positive `is not None` narrowing lets the tuple be subscripted
        # (an `is None` + `else` branch does NOT narrow here -- json.py's
        # `separators` precedent).
        if _c_utime(p, True, times[0], times[1]) != 0:
            _raise_errno(p)
        return
    if _c_utime(p, False, 0.0, 0.0) != 0:
        _raise_errno(p)


@__noexcept__
def _c_readlink(path: str, out: _DirStep) -> int:
    return __emit_cpp__[int]("""
    [&]() -> int64_t {
        char __buf[4096];
        int64_t __n = NatPy::rt::os::readlink_(path->c_str(), __buf, INT64_C(4096));
        if (__n < 0) return INT64_C(-1);
        out->name = NatPy::rt::natpy_make_ref<str>(std::string(__buf, static_cast<size_t>(__n)));
        return INT64_C(0);
    }()
    """)


def readlink(path: PathLike) -> str:
    """Return the path the symlink *path* points to. Raises the matching
    `OSError` subclass on failure (a non-symlink argument raises a plain
    `OSError` with `errno == EINVAL`).

    Deviation -- **stub on Windows**: `readlink_` there just sets
    `errno = EINVAL`, so every Windows call raises `OSError`. CPython's
    Windows `os.readlink` needs ~80 lines of reparse-point parsing
    (`FSCTL_GET_REPARSE_POINT` + `REPARSE_DATA_BUFFER`); deferred until a
    consumer needs it. Targets longer than 4095 bytes are truncated.
    """
    p: str = fspath(path)
    step: _DirStep = _DirStep()
    if _c_readlink(p, step) != 0:
        _raise_errno(p)
    return step.name
