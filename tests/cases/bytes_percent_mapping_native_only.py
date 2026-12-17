# natpy-test: kind=native-only expect=run
# summary: deliberate NatPy/CPython divergences in bytes formatting -- `%(key)b` (a mapping right-hand side) raises
#   TypeError('format requires a mapping') where CPython formats from a dict of bytes keys, and an `array` operand is
#   not bytes-like for `%b` (no buffer protocol)
# exercises: 02-runtime-library/strings.md §8

from __future__ import annotations

from array import array


def test_mapping_rhs_rejected() -> None:
    mapping: dict[bytes, bytes] = {b"a": b"x"}
    caught = ""
    try:
        b"%(a)b" % mapping
    except TypeError as e:
        caught = str(e)
    assert caught == "format requires a mapping"


def test_array_is_not_bytes_like() -> None:
    caught = ""
    try:
        b"%b" % array("B", [1, 2])
    except TypeError as e:
        caught = str(e)
    assert caught == "%b requires a bytes-like object, or an object that implements __bytes__, not 'array'"


def test_positional_forms_still_work() -> None:
    assert b"%b|%d" % (b"x", 3) == b"x|3"
    assert b"%s" % b"plain" == b"plain"


def __main__() -> int:
    test_mapping_rhs_rejected()
    test_array_is_not_bytes_like()
    test_positional_forms_still_work()
    return 0
