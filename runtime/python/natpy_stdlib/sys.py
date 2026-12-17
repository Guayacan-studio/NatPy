"""sys -- system-specific parameters and functions.

`scope-triage.md` originally excluded ``sys`` wholesale: interpreter
introspection (frames, ``getrecursionlimit``, ``settrace``, ``modules``,
``path``, ...) is meaningless for an AOT-compiled native binary with no
embedded interpreter. Wave 4 carves out the subset that *is* meaningful
for a compiled program -- the process's argv, exit status, standard
streams, and a handful of static platform facts -- because `logging` and
`argparse` need it. Everything interpreter-shaped stays excluded.

Implemented surface:

* ``argv: list[str]`` -- the real process argument vector. The generated
  bootstrap ``main(argc, argv)`` hands it to ``natpy_rt_process_init``
  before any module initializes (`src/codegen/emit_bootstrap.cpp`);
  ``natpy_rt/sys_native.h`` falls back to the platform's ambient snapshot
  for a host that starts the runtime without one. ``argv[0]`` is the program name as
  invoked (may be a bare name, not an absolute path).
* ``exit(code=0)`` -- raises ``SystemExit(code)``. The generated
  ``main()`` catches it and returns ``code`` as the process exit status.
  **Deviation:** ``SystemExit`` derives from ``Exception`` here (no
  ``BaseException`` in NatPy), so ``except Exception:`` catches it; and
  ``code`` is always an ``int`` (CPython also allows ``None``/``str``).
* ``stdout`` / ``stderr`` / ``stdin`` -- real ``io.TextIOWrapper``
  instances over the process's standard C ``FILE*`` streams (via
  ``io._StdStream``), so ``isinstance(sys.stdout, io.TextIOWrapper)`` is
  ``True`` exactly as in CPython. The bare names ``stdout``/``stderr``/
  ``stdin`` spell ``<cstdio>``'s object-like macros; the general
  reserved-identifier mangler (``cpp_safe_identifier`` in
  ``src/codegen/type_mapping.cpp``) emits every such name with a ``_npy7``
  suffix at its declaration and every reference, so the Python-visible
  ``sys.stdout`` stays ``sys.stdout``. The wrappers do no newline
  translation of their own (``newline="\\n"``): the C library's text-mode
  streams already turn ``"\\n"`` into the platform line terminator.
* ``platform: str`` -- ``"darwin"`` / ``"linux"`` / ``"win32"``, chosen
  at compile time. Any non-Apple, non-Windows target reports ``"linux"``.
* ``maxsize: int`` -- ``2**63 - 1`` (NatPy ``int`` is ``int64``).
* ``byteorder: str`` -- ``"little"`` / ``"big"`` from ``std::endian``.
* ``executable: str`` -- best effort: ``argv[0]`` unresolved, or ``""``.
  **Deviation:** CPython returns the absolute path to the interpreter;
  there is no interpreter here, and no ``realpath``/``_NSGetExecutablePath``
  resolution is done, so this is just ``argv[0]`` verbatim.
* ``version: str`` -- kept from the original carve-out.

Deliberately NOT implemented (and why): ``version_info`` (a plain tuple
would drift against whatever real CPython the ``kind=case`` oracle runs,
whose minor version is not 14); ``path`` / ``modules`` / ``meta_path``
(no import system at runtime); ``settrace`` / ``setprofile`` /
``_getframe`` / ``getrecursionlimit`` (no interpreter);
``setrecursionlimit`` (the C++ stack is the limit); ``stdlib_module_names``
/ ``builtin_module_names``; ``flags`` / ``float_info`` / ``hash_info``;
``exc_info`` / ``exception`` (not provided yet: `traceback.format_exc()`
renders the exception being handled) and ``excepthook`` (an exception that
escapes the program is reported on stderr and exits with status 1, with no
hook; wrap the body of ``__main__`` in ``try``/``except Exception`` to
handle it yourself).
"""
from __future__ import annotations

import io
from typing import NoReturn

from natpy import __cpp_include__, __emit_cpp__, __noexcept__


# The module-level names `stdin`/`stdout`/`stderr` spell `<cstdio>`'s
# object-like macros; the general reserved-identifier mangler
# (`cpp_safe_identifier`, `src/codegen/type_mapping.cpp`) emits them with a
# `_npy7` suffix at the declaration and every reference, so no capture or
# `#undef` bracket is needed here and nothing in this module needs
# `<cstdio>`.
#
# `<bit>`: `std::endian` for `byteorder`. `<natpy_rt/sys_native.h>`: the
# argv snapshot.
__cpp_include__("<bit>")
__cpp_include__("<natpy_rt/sys_native.h>")


version: str = "3.14.6 (NatPy)"

maxsize: int = 9223372036854775807


@__noexcept__
def _argv_count() -> int:
    return __emit_cpp__[int]("NatPy::rt::natpy_rt_argv_count()")


@__noexcept__
def _argv_at(i: int) -> str:
    return __emit_cpp__[str](
        "NatPy::rt::natpy_make_ref<str>(std::string(NatPy::rt::natpy_rt_argv_at(i)))"
    )


def _get_argv() -> list[str]:
    out: list[str] = []
    n: int = _argv_count()
    i: int = 0
    while i < n:
        out.append(_argv_at(i))
        i += 1
    if len(out) == 0:
        out.append("")
    return out


argv: list[str] = _get_argv()


def _first_argv() -> str:
    if len(argv) > 0:
        return argv[0]
    return ""


executable: str = _first_argv()


platform: str = __emit_cpp__[str]("""
[&]() -> NatPy::rt::Ref<str> {
#if defined(_WIN32)
    return NatPy::rt::natpy_make_ref<str>(std::string("win32"));
#elif defined(__APPLE__)
    return NatPy::rt::natpy_make_ref<str>(std::string("darwin"));
#else
    return NatPy::rt::natpy_make_ref<str>(std::string("linux"));
#endif
}()
""")


byteorder: str = __emit_cpp__[str](
    "NatPy::rt::natpy_make_ref<str>(std::string("
    "std::endian::native == std::endian::little ? \"little\" : \"big\"))"
)


# The standard streams as real `io.TextIOWrapper`s. `io._StdStream` is a
# non-owning `RawIOBase` over the C `FILE*`; the buffered layer matches
# CPython's own `TextIOWrapper(BufferedWriter(FileIO(...)))` composition.
#
# `newline="\n"`: the wrapper does no newline translation here -- the C library's text-mode streams already
# turn "\n" into the platform line terminator (and back), so a second translation would double it.
stdin: io.TextIOWrapper = io.TextIOWrapper(io.BufferedReader(io._StdStream(0)), newline="\n")
stdout: io.TextIOWrapper = io.TextIOWrapper(io.BufferedWriter(io._StdStream(1)), newline="\n")
stderr: io.TextIOWrapper = io.TextIOWrapper(io.BufferedWriter(io._StdStream(2)), newline="\n")


def exit(code: int = 0) -> NoReturn:
    """Raise ``SystemExit(code)``. The generated ``main()`` catches it and
    returns ``code`` as the process exit status
    (`src/codegen/emit_bootstrap.cpp`). Unlike CPython's
    ``BaseException``-derived ``SystemExit``, this is ``Exception``-derived,
    so ``except Exception:`` in user code will catch it."""
    raise SystemExit(code)
