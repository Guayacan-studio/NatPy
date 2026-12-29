# natpy-test: kind=error expect=error error-stage=check
# summary: array()'s typecode must be a string literal -- a dynamic/variable
#   first argument is rejected at compile time (the element width is a
#   compile-time property, not a runtime one)
# exercises: runtime/python/natpy_stdlib/array.py, sema/checker.cpp's
#   `array(...)` literal-typecode dispatch
# expect-error: array() requires a string-literal typecode as its first argument
from __future__ import annotations

from array import array


def __main__() -> int:
    tc: str = "b"
    a = array(tc, [1, 2, 3])
    return 0
