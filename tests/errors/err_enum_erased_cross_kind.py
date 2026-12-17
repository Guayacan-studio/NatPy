# natpy-test: kind=error expect=error
# summary: one erased enum cannot bind another's slot, even with the same underlying type
# expect-error: cannot assign 'Other' to 'MyInt'
from __future__ import annotations
from enum import IntEnum, auto


class MyInt(IntEnum):
    A0 = auto()


class Other(IntEnum):
    B0 = auto()


def __main__() -> int:
    x: MyInt = Other.B0
    return 0
