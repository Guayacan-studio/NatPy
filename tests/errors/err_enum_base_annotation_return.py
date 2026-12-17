# natpy-test: kind=error expect=error
# summary: a bare plain `Enum` is only legal as a parameter annotation, never as a return type
# expect-error: a return type needs a concrete enum class
from __future__ import annotations
from enum import Enum, auto


class Mode(Enum):
    M0 = auto()


def pick() -> Enum:
    return Mode.M0


def __main__() -> int:
    return 0
