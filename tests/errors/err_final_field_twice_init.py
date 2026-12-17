# natpy-test: kind=error expect=error
# summary: assigning a Final class field twice inside __init__ is rejected
# exercises: classes-inheritance.md §5a-i
# expect-error: assigned more than once
from __future__ import annotations
from typing import Final


class Point:
    x: Final[int]

    def __init__(self, x: int) -> None:
        self.x = x
        self.x = x + 1


def __main__() -> int:
    return 0
