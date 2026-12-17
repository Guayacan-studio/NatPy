# natpy-test: kind=error expect=error
# summary: an IntEnum member assigned a str literal is rejected (CPython raises
#   ValueError from int('two') at class-creation time)
# expect-error: must be assigned a constant int literal
from __future__ import annotations
from enum import IntEnum


class Priority(IntEnum):
    LOW = 1
    HIGH = "two"


def __main__() -> int:
    return 0
