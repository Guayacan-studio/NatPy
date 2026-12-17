# natpy-test: kind=error expect=error error-stage=check
# summary: array()'s literal typecode must be one of the 12 supported codes
#   -- an unsupported one (including 'u'/'w', intentionally not implemented)
#   is a compile-time error, not a runtime ValueError, because NatPy resolves
#   the element width/signedness from the literal at compile time
# exercises: 05-stdlib/modules.md's `array` row, sema/checker.cpp's
#   `array(...)` literal-typecode dispatch
# expect-error: array() unsupported typecode
from __future__ import annotations

from array import array


def __main__() -> int:
    a = array("u", [1, 2, 3])
    return 0
