# natpy-test: kind=error expect=error
# summary: an @overload with a body of its own (functions-and-calls.md §11a) must name a `cython.*` type in its
#          parameters -- CPython never runs an overload's body, so a call it can make must run the implementation's --
#          and takes `@__inline__` from the implementation; a method's overloads may not be the same C++ types
#          (`cython.double` next to `float`), which only a free function's are given distinct C++ names for
# expect-error: @overload of 'parse' is not supported: only an overload whose parameters name a 'cython.*' type may have a body of its own
# expect-error: @overload of 'halve' is not supported: @__inline__ goes on the implementation
# expect-error: @overload of method 'scale' declares two overloads whose parameters are the same C++ types
from __future__ import annotations

from typing import overload

import cython
from natpy import __inline__


@overload
def parse(x: int) -> int:
    return x
@overload
def parse(x: str) -> int: ...
def parse(x: int | str) -> int:
    return 0


@overload
@__inline__
def halve(x: cython.float) -> cython.float:
    return x / 2.0
@overload
def halve(x: float) -> float: ...
def halve(x: cython.float | float) -> cython.float | float:
    return x / 2.0


class Meter:
    @overload
    def scale(self, k: cython.double) -> float: ...
    @overload
    def scale(self, k: float) -> float: ...
    def scale(self, k: cython.double | float) -> float:
        return k


def __main__() -> int:
    return 0
