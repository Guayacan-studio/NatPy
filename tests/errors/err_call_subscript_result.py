# natpy-test: kind=error expect=error
# summary: calling the result of a subscript directly (`fns[0](5)`) has no
#          codegen path -- rejected with an actionable diagnostic rather than
#          the misleading "a literal cannot be used as a type expression"
# expect-error: cannot call the result of a subscript directly
from __future__ import annotations
from typing import Callable


def twice(x: int) -> int:
    return x * 2


def __main__() -> int:
    fns: list[Callable[[int], int]] = []
    fns.append(twice)
    return fns[0](5)
