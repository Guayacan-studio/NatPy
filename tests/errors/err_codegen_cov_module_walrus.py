# natpy-test: kind=error expect=error error-stage=check
# summary: assignment expressions outside a function: in a module variable's value, in a comprehension there, and in a
#   class body; one in a lambda's body binds the lambda's own local and is fine
# expect-error: an assignment expression (':=') outside a function
from __future__ import annotations

from collections.abc import Callable

FINE: Callable[[int], int] = lambda n: (k := n) + k
A: int = (a := 3) + 1
B: list[int] = [(b := i) for i in range(3)]


def __main__() -> int:
    print(A, B, FINE(1))
    return 0
