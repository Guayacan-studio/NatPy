# natpy-test: kind=error expect=error error-stage=check
# summary: a bytearray item is an int -- assigning a str to it is a type error
# expect-error: 'str' is not assignable to 'int'
from __future__ import annotations


def __main__() -> int:
    ba: bytearray = bytearray(b"ab")
    ba[0] = "x"
    return 0
