# natpy-test: kind=native-only expect=run
# summary: deliberate NatPy/CPython divergences in dunder dispatch that
#   cannot be differentially tested -- `with`'s __exit__ always receives traceback=None
# exercises: dunder-methods.md §3a, §9
#
# The case below is a deliberate NatPy/CPython divergence, so it cannot
# be a `kind=case` differential fixture against the CPython oracle. (A truth test
# of a class with __len__ but no __bool__ is no divergence: it consults __len__,
# as CPython does -- see dunder_protocols.py.)
#
# - `with`'s __exit__ third argument (traceback): real CPython passes a
#   genuine traceback object while an exception is propagating; NatPy has no
#   runtime traceback/stack-frame type at all (out of scope for v1), so it
#   always passes None, on both the clean path and the exception path. See
#   dunder_protocols.py for the CPython-compatible parts of `with`'s
#   behavior (__enter__ binding, __exit__ suppression/propagation, multiple
#   context managers).
#
# `native-only` builds and runs the NatPy binary only, self-checked via
# assert/exit code, no oracle comparison.
from __future__ import annotations
from typing_extensions import final


# ---- with_traceback_always_none ----

class TracebackProbe:
    saw_traceback_none_on_exception: bool
    saw_traceback_none_on_clean_path: bool

    def __init__(self) -> None:
        self.saw_traceback_none_on_exception = False
        self.saw_traceback_none_on_clean_path = False

    def __enter__(self) -> None:
        pass

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> bool:
        if exc_type is None:
            self.saw_traceback_none_on_clean_path = traceback is None
        else:
            self.saw_traceback_none_on_exception = traceback is None
        return True


def test_with_traceback_always_none() -> None:
    probe: TracebackProbe = TracebackProbe()
    with probe:
        pass
    assert probe.saw_traceback_none_on_clean_path

    with probe:
        raise ValueError('boom')
    assert probe.saw_traceback_none_on_exception


# ---- typing_extensions ----

@final
class FinalByExtensions:
    """`typing_extensions`, which CPython's library lacks, exports the same `final` as `typing`."""

    def value(self) -> int:
        return 3


def __main__() -> int:
    assert FinalByExtensions().value() == 3
    test_with_traceback_always_none()
    return 0
