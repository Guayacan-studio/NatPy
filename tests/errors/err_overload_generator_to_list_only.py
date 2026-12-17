# natpy-test: kind=error expect=error error-stage=check
# summary: a generator expression is not a list -- it cannot select a list[int] overload
# exercises: 03-semantics/functions-and-calls.md §11
# expect-error: a generator expression of 'int' is not assignable to 'list[int]'
from __future__ import annotations

from typing import overload


@overload
def total(x: int) -> int: ...
@overload
def total(x: list[int]) -> int: ...
def total(x: int | list[int]) -> int:
    if isinstance(x, int):
        return x
    return len(x)


def __main__() -> int:
    n = total(i for i in range(3))
    return n
