# natpy-test: kind=error expect=error
# summary: a decorator that only one arm of a conditional import binds to a compiler marker is rejected, not taken for
#   what the unselected arm says; arms that agree are fine, and a relative import cannot leave the top-level package
# exercises: 03-semantics/function-decorators.md §2, 03-semantics/modules.md §2a
# expect-error: decorator '@cache' is 'functools.cache' in one arm of a conditional import and 'mydeco.cache' in the other
# expect-error: relative import beyond the top-level package
from __future__ import annotations

if True:
    from functools import cache
    from typing import final
else:
    from mydeco import cache
    from typing_extensions import final

from . import sibling


@cache
def twice(x: int) -> int:
    return 2 * x


@final
class Agreed:
    pass


def __main__() -> int:
    return twice(0)
