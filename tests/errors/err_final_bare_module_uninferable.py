# natpy-test: kind=error expect=error
# summary: a module-level bare Final whose initializer is None alone gives no declarable type and is rejected
#   at interface resolution, pointing at Final[T]
# exercises: modules.md §8
# expect-error: Final[T]
from __future__ import annotations
from typing import Final

NOTHING: Final = None


def __main__() -> int:
    return 0
