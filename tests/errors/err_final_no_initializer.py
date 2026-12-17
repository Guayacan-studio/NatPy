# natpy-test: kind=error expect=error
# summary: Final without an initializer at its declaration is rejected
# exercises: modules.md §8
# expect-error: Final requires an initializer
from __future__ import annotations
from typing import Final


def __main__() -> int:
    x: Final[int]
    return 0
