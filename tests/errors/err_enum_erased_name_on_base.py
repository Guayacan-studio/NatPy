# natpy-test: kind=error expect=error
# summary: .name on a bare IntEnum needs a concrete class -- the erased value does not say which enum it came from
# expect-error: '.name' needs a concrete enum class
from __future__ import annotations
from enum import IntEnum, auto


class MyInt(IntEnum):
    A0 = auto()


def label(v: IntEnum) -> str:
    return v.name


def __main__() -> int:
    return len(label(MyInt.A0))
