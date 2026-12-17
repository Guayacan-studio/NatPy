# natpy-test: kind=error expect=error error-stage=check
# summary: `*x` in a display over a value with no element type (an int) is a compile-time error
# expect-error: cannot unpack a value of type 'int' with '*'
from __future__ import annotations


def __main__() -> int:
    n = 5
    xs = [1, *n]
    return len(xs)
