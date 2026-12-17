# natpy-test: kind=error expect=error
# summary: reassigning a Final local variable is rejected
# exercises: modules.md §8
# expect-error: cannot assign to Final name
from __future__ import annotations
from typing import Final


def __main__() -> int:
    x: Final[int] = 10
    x = 20
    return 0
