# natpy-test: kind=error expect=error
# summary: a nested def using nonlocal to mutate a captured outer variable is rejected
# exercises: control-flow.md
# expect-error: closures cannot mutate a captured outer variable
from __future__ import annotations
from typing import Callable


def make_counter() -> Callable[[], int]:
    count = 0

    def increment() -> int:
        nonlocal count
        count += 1          # mutates the outer scope through the closure
        return count

    return increment
