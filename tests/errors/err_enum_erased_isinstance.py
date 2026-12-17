# natpy-test: kind=error expect=error
# summary: isinstance() against an erased StrEnum is rejected -- it erases to str at runtime
# expect-error: carries no runtime type of its own
from __future__ import annotations
from enum import StrEnum, auto


class MyStr(StrEnum):
    A0 = auto()


def __main__() -> int:
    b = isinstance(MyStr.A0, MyStr)
    return 0
