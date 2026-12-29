# natpy-test: kind=case expect=run
# summary: signal -- the six ISO C signal numbers (SIGABRT/SIGFPE/SIGILL/
#          SIGINT/SIGSEGV/SIGTERM), the POSIX-and-Windows intersection.
#          Real CPython `signal` attributes, so oracle-differential.
# exercises: runtime/python/natpy_stdlib/signal.py

from __future__ import annotations
from signal import SIGABRT, SIGFPE, SIGILL, SIGINT, SIGSEGV, SIGTERM
from test_registry import ITestRegistry

# `from signal import ...` (not `signal.SIGINT`): the `<csignal>` macros
# are undef-captured in signal.py's header, so the from-import form is the
# only one that emits the consumer-side `#undef`. All six names are real
# CPython `signal` module attributes on both POSIX and Windows, so every
# assertion below is oracle-differential.


def test_iso_c_signal_values() -> None:
    # SIGINT/SIGILL/SIGFPE/SIGSEGV/SIGTERM have the same number on every
    # platform (C standard + Microsoft CRT agree).
    assert SIGINT == 2
    assert SIGILL == 4
    assert SIGFPE == 8
    assert SIGSEGV == 11
    assert SIGTERM == 15


def test_sigabrt_is_positive_and_distinct() -> None:
    # SIGABRT is 6 on POSIX but 22 in Microsoft's CRT -- both NatPy and the
    # oracle read the same platform macro, so only relational facts are
    # asserted, never a literal value.
    assert SIGABRT > 0
    assert SIGABRT != SIGTERM
    assert SIGABRT != SIGINT


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_iso_c_signal_values, test_iso_c_signal_values.__name__)
    registry.add_test_method(test_sigabrt_is_positive_and_distinct, test_sigabrt_is_positive_and_distinct.__name__)
