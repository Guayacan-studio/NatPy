# natpy-test: kind=native-only expect=run
# summary: the exact OverflowError text of an `a[i] = v` store for the wider typecodes, which NatPy words
#   from the C type's width (CPython's text differs: "Python int too large to convert to C long", ...)
# exercises: runtime/python/natpy_stdlib/array.py, array.array's native `setitem`

from __future__ import annotations

from array import array


def store_msg(a: array[int], v: int) -> str:
    try:
        a[0] = v
    except OverflowError as e:
        return str(e)
    return ""


def test_four_byte_typecodes() -> None:
    i = array("i", [0])
    assert store_msg(i, 2147483648) == "signed integer is greater than maximum"
    assert store_msg(i, -2147483649) == "signed integer is less than minimum"
    u = array("I", [0])
    assert store_msg(u, 4294967296) == "unsigned int is greater than maximum"
    assert store_msg(u, -1) == "unsigned int is less than minimum"


def test_eight_byte_unsigned() -> None:
    q = array("Q", [0])
    assert store_msg(q, -1) == "unsigned long long is less than minimum"
    assert store_msg(q, 9223372036854775807) == ""
    assert q[0] == 9223372036854775807


def __main__() -> int:
    test_four_byte_typecodes()
    test_eight_byte_unsigned()
    return 0
