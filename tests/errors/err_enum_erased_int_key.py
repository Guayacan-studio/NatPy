# natpy-test: kind=error expect=error
# summary: a bare int cannot key a dict[IntEnum, V] -- the erasure only runs the other way
# expect-error: cannot assign 'int' to 'MyInt'
from __future__ import annotations
from enum import IntEnum, auto


class MyInt(IntEnum):
    A0 = auto()


def __main__() -> int:
    counts: dict[MyInt, bool] = {}
    counts[23] = True
    return 0
