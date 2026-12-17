# natpy-test: kind=error expect=error
# summary: assigning a Final class field outside __init__ is rejected
# exercises: classes-inheritance.md §5a-i
# expect-error: cannot assign to Final field
from __future__ import annotations
from typing import Final


class Point:
    x: Final[int]

    def __init__(self, x: int) -> None:
        self.x = x

    def reset(self) -> None:
        self.x = 0


def __main__() -> int:
    return 0
