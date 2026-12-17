# natpy-test: kind=native-only expect=run
# summary: os.O_BINARY -- the one os constant that can't be oracle-
#   differential: POSIX CPython's `os` has no `O_BINARY` at all
#   (posixmodule.c guards it with `#ifdef O_BINARY`), so `from os import
#   O_BINARY` is an ImportError under the oracle on macOS/Linux. NatPy
#   keeps it (0 on POSIX) as a portable flag. Everything else in the fd /
#   process layer is now covered by the `os_*_wave3.py` kind=case fixtures.
# exercises: 05-stdlib/modules.md's `os` row (Wave 3 expansion)

from __future__ import annotations
from os import O_BINARY, O_RDONLY, O_WRONLY, O_CREAT, O_TRUNC


def test_o_binary_is_a_usable_int() -> None:
    assert O_BINARY >= 0            # exactly 0 on POSIX; the Windows flag elsewhere
    assert O_RDONLY >= 0
    assert O_WRONLY > 0
    assert O_CREAT > 0
    assert O_TRUNC > 0
    # OR-ing O_BINARY into a flag set is a no-op on POSIX, a real bit on
    # Windows -- either way the result stays >= the base flag.
    assert (O_WRONLY | O_BINARY) >= O_WRONLY


def __main__() -> int:
    test_o_binary_is_a_usable_int()
    return 0
