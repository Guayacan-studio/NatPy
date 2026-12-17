# natpy-test: kind=error expect=error
# summary: a call no @overload signature accepts is a compile-time error
#          (functions-and-calls.md §11), even when the implementation's own
#          annotation would accept it -- callers only ever see the overloads
# expect-error: no @overload of 'scale' accepts argument types (str)
from __future__ import annotations

from typing import overload


@overload
def scale(x: int) -> int: ...
@overload
def scale(x: float) -> float: ...
def scale(x: int | float | str) -> int | float:
    if isinstance(x, str):
        return 0
    return x * 2


def __main__() -> int:
    print(scale("a"))
    return 0
