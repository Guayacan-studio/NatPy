# natpy-test: kind=error expect=error
# summary: an IntEnum member cannot bind a concrete StrEnum parameter
# expect-error: cannot assign 'Kind' to 'Mode'
from __future__ import annotations
from enum import StrEnum, IntEnum, auto


class Mode(StrEnum):
    M0 = auto()


class Kind(IntEnum):
    K0 = auto()


def label(v: Mode) -> str:
    return v.value


def __main__() -> int:
    print(label(Kind.K0))
    return 0
