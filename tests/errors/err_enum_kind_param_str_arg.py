# natpy-test: kind=error expect=error
# summary: a bare str cannot bind a concrete StrEnum parameter -- the erasure only runs the other way
# expect-error: cannot assign 'str' to 'Mode'
from __future__ import annotations
from enum import StrEnum, auto


class Mode(StrEnum):
    M0 = auto()


def label(v: Mode) -> str:
    return v.value


def __main__() -> int:
    print(label("M0"))
    return 0
