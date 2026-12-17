# natpy-test: kind=error expect=error
# summary: a memoized function keys its cache on positional-or-keyword parameters, so a `*args` parameter
#   is a clear diagnostic rather than a miscompile.
# exercises: docs/05-stdlib/modules.md (`functools` row)
# expect-error: @lru_cache on 'total'
from __future__ import annotations

from functools import lru_cache


@lru_cache(maxsize=4)
def total(*values: int) -> int:
    result: int = 0
    for value in values:
        result += value

    return result


def __main__() -> int:
    return total(1, 2)
