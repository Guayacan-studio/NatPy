# natpy-test: kind=error expect=error error-stage=check
# summary: array('i', [1.5]): a float element cannot initialize an int array
# expect-error: no @overload of '__init__' accepts
from __future__ import annotations

from array import array


def __main__() -> int:
    a = array("i", [1.5])
    return 0
