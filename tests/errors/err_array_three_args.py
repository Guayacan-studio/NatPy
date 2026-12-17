# natpy-test: kind=error expect=error error-stage=check
# summary: array() takes the typecode and at most one initializer
# expect-error: array() takes at most 2 arguments
from __future__ import annotations

from array import array


def __main__() -> int:
    a = array("i", [1], [2])
    return 0
