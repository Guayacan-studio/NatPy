# natpy-test: kind=error expect=error
# summary: @overload signatures must be followed by their undecorated
#          implementation (functions-and-calls.md §11)
# expect-error: 'area' is declared with @overload but has no implementation
from __future__ import annotations

from typing import overload


@overload
def area(side: int) -> int: ...
@overload
def area(side: float) -> float: ...


def __main__() -> int:
    return 0
