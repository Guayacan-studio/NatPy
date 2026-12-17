# natpy-test: kind=error expect=error
# summary: only a method of a non-generic reference class can be memoized -- the receiver joins the cache
#   key as a plain handle -- so a method of a generic class is a clear diagnostic.
# exercises: docs/05-stdlib/modules.md (`functools` row)
# expect-error: only a method of a non-generic reference class
from __future__ import annotations

from functools import lru_cache


class Box[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    @lru_cache(maxsize=2)
    def twice(self, n: int) -> int:
        return n * 2


def __main__() -> int:
    return Box[int](1).twice(2)
