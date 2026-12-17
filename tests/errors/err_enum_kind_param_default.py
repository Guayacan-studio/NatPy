# natpy-test: kind=error expect=error
# summary: an enum-kind parameter cannot have a default -- there would be no type to infer the instantiation from
# expect-error: cannot have a default value
from __future__ import annotations
from enum import Enum, auto


class Mode(Enum):
    M0 = auto()


def label(v: Enum = Mode.M0) -> str:
    return v.name


def __main__() -> int:
    return 0
