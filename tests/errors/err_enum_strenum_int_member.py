# natpy-test: kind=error expect=error
# summary: a StrEnum member assigned an int literal is rejected (CPython raises
#   TypeError "4 is not a string" at class-creation time)
# expect-error: must be assigned a constant str literal
from __future__ import annotations
from enum import StrEnum


class Mode(StrEnum):
    FAST = "fast"
    SLOW = 4


def __main__() -> int:
    return 0
