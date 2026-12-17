# natpy-test: kind=error expect=error
# summary: `*args: Enum` is rejected -- a bare plain `Enum` only desugars as a whole, non-variadic parameter
# expect-error: a variadic parameter needs a concrete enum class
from __future__ import annotations
from enum import Enum, auto


class Kind(Enum):
    K0 = auto()


def total(*vs: Enum) -> int:
    return len(vs)


def __main__() -> int:
    return 0
