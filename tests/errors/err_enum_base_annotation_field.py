# natpy-test: kind=error expect=error
# summary: a bare plain `Enum` is only legal as a parameter annotation, never as a field type
# expect-error: a field type needs a concrete enum class
from __future__ import annotations
from enum import Enum, auto


class Mode(Enum):
    M0 = auto()


class Holder:
    m: Enum

    def __init__(self, m: Mode) -> None:
        self.m = m


def __main__() -> int:
    return 0
