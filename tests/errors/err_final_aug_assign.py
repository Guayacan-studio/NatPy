# natpy-test: kind=error expect=error
# summary: augmented assignment to a Final local variable is rejected
# exercises: modules.md §8
# expect-error: cannot assign to Final name
from __future__ import annotations
from typing import Final


def __main__() -> int:
    x: Final[int] = 10
    x += 1
    return 0
