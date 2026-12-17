# natpy-test: kind=error expect=error error-stage=check
# summary: array('i', "s"): a str is not a valid initializer (CPython: TypeError)
# expect-error: no @overload of '__init__' accepts
from __future__ import annotations

from array import array


def __main__() -> int:
    a = array("i", "s")
    return 0
