# natpy-test: kind=error expect=error
# summary: a second module-level declaration of a Final name is rejected
# exercises: modules.md §8
# expect-error: is already defined at line 8
from __future__ import annotations
from typing import Final

X: Final[int] = 1
X: int = 2


def __main__() -> int:
    return 0
