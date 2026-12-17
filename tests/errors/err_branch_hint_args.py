# natpy-test: kind=error expect=error error-stage=check
# summary: the natpy shim's likely()/unlikely() take exactly one positional bool, so they stay the identity CPython runs:
#          a non-bool condition, a missing or extra argument and a keyword argument are compile errors
# expect-error: unlikely() takes a bool condition, not 'int' (compare it explicitly)
# expect-error: likely() takes a bool condition, not 'list[int]' (compare it explicitly)
# expect-error: likely() takes exactly one positional bool argument
# expect-error: unlikely() takes exactly one positional bool argument
# expect-error: unlikely() takes exactly one positional bool argument
from __future__ import annotations

from natpy import likely, unlikely


def __main__() -> int:
    n = 3
    items = [1, 2]
    if unlikely(n):
        return 1
    if likely(items):
        return 2
    if likely():
        return 3
    if unlikely(n > 1, n > 2):
        return 4
    if unlikely(cond=n > 1):
        return 5
    return 0
