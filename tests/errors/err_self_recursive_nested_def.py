# natpy-test: kind=error expect=error
# summary: a nested def that calls itself is rejected (no self-recursive closures)
# exercises: control-flow.md
# expect-error: closures cannot self-reference
from __future__ import annotations


def make_counter() -> int:
    def rec(n: int) -> int:
        if n <= 0:
            return 0
        return n + rec(n - 1)

    return rec(5)
