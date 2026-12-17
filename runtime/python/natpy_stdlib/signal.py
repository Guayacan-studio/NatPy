"""signal -- the six ISO C signal numbers, and nothing else.

CPython's `signal` module exposes a large, platform-dependent surface.
The intersection of POSIX and Windows is exactly the six signals the C
standard mandates -- which is precisely what CPython's own
`valid_signals()` builds on Windows minus `SIGBREAK`
(`Modules/signalmodule.c`). This module is that intersection:
``SIGABRT``, ``SIGFPE``, ``SIGILL``, ``SIGINT``, ``SIGSEGV``, ``SIGTERM``.

Deliberately NOT here: ``signal()`` / ``getsignal()`` / ``raise_signal()``
/ ``alarm()`` / ``SIG_DFL`` / ``SIG_IGN`` / the ``Signals`` enum -- NatPy
has no interpreter signal-handling machinery to hook -- and every
POSIX-only (``SIGKILL``/``SIGQUIT``/``SIGHUP``/...) or Windows-only
(``SIGBREAK``/``CTRL_C_EVENT``) name.

The values are the platform's own `<csignal>` macros, so they are NOT
portable integers: ``SIGINT``/``SIGILL``/``SIGFPE``/``SIGSEGV``/
``SIGTERM`` are 2/4/8/11/15 everywhere, but ``SIGABRT`` is 6 on POSIX and
22 in Microsoft's CRT. A differential fixture must assert relational
facts for ``SIGABRT``, never a literal value.

Import-by-name only (``from signal import SIGINT``): the `<csignal>`
macros are captured out of the header, so ``import signal;
signal.SIGINT`` re-expands the macro in the consumer TU and fails to
compile -- the same constraint `os`'s ``O_*`` flags have.
"""
from __future__ import annotations

from natpy import __cpp_include__, __emit_cpp__


# All six are defined by `<csignal>` on every platform (ISO C), so the
# plain value-accessor form of `undef_capture` works for all of them --
# no hand-rolled `#ifdef` fallback needed.
__cpp_include__(
    "<csignal>",
    undef_capture={
        "SIGABRT": int, "SIGFPE": int, "SIGILL": int,
        "SIGINT": int, "SIGSEGV": int, "SIGTERM": int,
    },
)


SIGABRT: int = __emit_cpp__[int]("natpy_captured_SIGABRT()")
SIGFPE:  int = __emit_cpp__[int]("natpy_captured_SIGFPE()")
SIGILL:  int = __emit_cpp__[int]("natpy_captured_SIGILL()")
SIGINT:  int = __emit_cpp__[int]("natpy_captured_SIGINT()")
SIGSEGV: int = __emit_cpp__[int]("natpy_captured_SIGSEGV()")
SIGTERM: int = __emit_cpp__[int]("natpy_captured_SIGTERM()")
