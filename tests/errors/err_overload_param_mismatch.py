# natpy-test: kind=error expect=error
# summary: each @overload must declare its implementation's parameters (same
#          names, kinds, order) -- NatPy compiles every overload from the
#          implementation's body (functions-and-calls.md §11)
# expect-error: parameter 'y' does not match the implementation's parameter 'x'
from __future__ import annotations

from typing import overload


@overload
def shift(y: int) -> int: ...
@overload
def shift(x: float) -> float: ...
def shift(x: int | float) -> int | float:
    return x + 1


def __main__() -> int:
    print(shift(1))
    return 0
