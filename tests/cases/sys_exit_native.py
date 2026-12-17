# natpy-test: kind=native-only expect=run
# summary: sys.exit -- raises SystemExit(code); the generated main()
#   catches it and returns `code` as the process exit status. native-only
#   because CPython's SystemExit is BaseException-derived (NatPy's is
#   Exception-derived) and because asserting a nonzero process exit status
#   is not expressible in the oracle-differential harness.
# exercises: 05-stdlib/modules.md's `sys` row (Wave 4); src/codegen/emit_bootstrap.cpp

from __future__ import annotations
import sys


def test_exit_raises_system_exit_carrying_the_code() -> None:
    caught: int = -1
    try:
        sys.exit(5)
    except SystemExit as e:
        caught = e.code
    assert caught == 5


def test_exit_default_code_is_zero() -> None:
    caught: int = -1
    try:
        sys.exit()
    except SystemExit as e:
        caught = e.code
    assert caught == 0


def test_system_exit_is_catchable_as_exception() -> None:
    caught: bool = False
    try:
        sys.exit(1)
    except Exception:
        caught = True
    assert caught


def __main__() -> int:
    test_exit_raises_system_exit_carrying_the_code()
    test_exit_default_code_is_zero()
    test_system_exit_is_catchable_as_exception()
    # Uncaught on purpose: the generated main() catches SystemExit and
    # returns .code, so the process exits cleanly with status 0. This is
    # the end-to-end check that the bootstrap catch clause works.
    sys.exit(0)
    return 1
