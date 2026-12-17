# natpy-test: kind=error expect=error error-stage=check
# summary: array() takes no keyword arguments (CPython: TypeError)
# expect-error: array() takes no keyword arguments
from __future__ import annotations

from array import array


def __main__() -> int:
    a = array(typecode="i")
    return 0
