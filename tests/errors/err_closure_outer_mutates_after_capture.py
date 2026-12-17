# natpy-test: kind=error expect=error
# summary: the enclosing scope reassigning a variable after a closure captured it is rejected
# exercises: control-flow.md
# expect-error: closures cannot mutate a captured outer variable
from __future__ import annotations
from typing import Callable


def make_adder(x: int) -> Callable[[int], int]:
    def add_x(y: int) -> int:
        return x + y

    x = x + 1     # 'x' was already captured by value into 'add_x' above
    return add_x
