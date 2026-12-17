# natpy-test: kind=error expect=error error-stage=check
# summary: a class used as a Callable value is checked like the constructor call it lowers to -- a Callable slot
#   taking more arguments than __init__ accepts is rejected
# exercises: 03-semantics/functions-and-calls.md §10a
# expect-error: too many positional arguments to '__init__'
from __future__ import annotations

from typing import Callable


class C:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def __main__() -> int:
    make: Callable[[int, int], C] = C
    return make(1, 2).n
