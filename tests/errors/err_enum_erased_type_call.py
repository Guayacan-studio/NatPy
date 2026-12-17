# natpy-test: kind=error expect=error
# summary: type() on an erased IntEnum is rejected -- it carries no runtime type of its own
# expect-error: carries no runtime type of its own
from __future__ import annotations
from enum import IntEnum, auto


class MyInt(IntEnum):
    A0 = auto()


def __main__() -> int:
    t = type(MyInt.A0)
    return 0
