# natpy-test: kind=error expect=error error-stage=check
# summary: a bare Final whose initializer gives no declarable type (an empty list literal) is rejected,
#   pointing at Final[T]
# exercises: modules.md §8
# expect-error: Final[T]
from __future__ import annotations
from typing import Final


def __main__() -> int:
    x: Final = []
    return len(x)
