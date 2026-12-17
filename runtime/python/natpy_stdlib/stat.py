"""stat -- the file-type predicates `os.path` needs, and nothing else.

CPython's `stat` module is a large table of `st_mode` bit constants and
helpers. NatPy exposes only the three `S_IS*` predicates that the
stat-based `os.path` functions (`isdir`/`isfile`/`islink`/...) require,
implemented over the same `<sys/stat.h>` classification that
`natpy_rt/os_native.h` already wraps for `os.stat` (the `S_IF*` macros are
not portable to MSVC, which is why the logic lives in that header).

Deliberately NOT here: the `S_IF*` / `ST_*` constants, `S_IMODE`,
`S_IFMT`, `filemode()`, and the Windows `FILE_ATTRIBUTE_*` set.
"""
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__, __noexcept__


__cpp_include__(
    "<natpy_rt/os_native.h>",
    # `<sys/stat.h>` (pulled in transitively) defines `S_ISDIR`/`S_ISREG`/
    # `S_ISLNK` as macros, which would rewrite this module's own
    # same-named functions below. Undef-only: os_native.h's own
    # `mode_isdir` etc. bodies use the live macros (parsed before this
    # undef takes effect -- same bracket os.py relies on for `st_atime`).
    undef_capture={"S_ISDIR": None, "S_ISREG": None, "S_ISLNK": None},
)


@__noexcept__
def S_ISDIR(mode: int) -> bool:
    """True if *mode* (an `os.stat_result.st_mode`) is a directory."""
    return __emit_cpp__[bool]("(NatPy::rt::os::mode_isdir(mode) != 0)")


@__noexcept__
def S_ISREG(mode: int) -> bool:
    """True if *mode* is a regular file."""
    return __emit_cpp__[bool]("(NatPy::rt::os::mode_isreg(mode) != 0)")


@__noexcept__
def S_ISLNK(mode: int) -> bool:
    """True if *mode* is a symbolic link (always False on Windows, where
    `os.lstat` cannot see one -- matching `os_native.h`)."""
    return __emit_cpp__[bool]("(NatPy::rt::os::mode_islnk(mode) != 0)")
