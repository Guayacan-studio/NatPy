# natpy-test: kind=error expect=error error-stage=check
# summary: comparisons that could only be wrong: a sequence with a tuple of other items; one final generic class at two
#   numbers
# expect-error: cannot compare incompatible types '_Sequence[int]' and 'tuple[int, str]' with '=='
# expect-error: cannot compare incompatible types 'Box[int]' and 'Box[float]' with '=='
from __future__ import annotations

from collections.abc import Sequence
from typing import final


@final
class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Table:
    def keys(self) -> set[int]:
        return {1}


def alike(xs: Sequence[int]) -> bool:
    return xs == (1, "a")


def __main__() -> int:
    d = {1: 2}
    print({1} == set(d.keys()), Table().keys() == {1}, {1} == {2}, alike([1]))
    print(Box(1) == Box(1.5))
    return 0
