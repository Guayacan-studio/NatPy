# natpy-test: kind=error expect=error error-stage=check
# summary: reading a bare `x: T` annotation-only local before it is ever assigned is a compile-time error
# expect-error: referenced before assignment
from __future__ import annotations


# A bare `x: T` (no initializer) legally declares `x` without giving it a
# value yet (docs/04-compiler-internals/known-gaps.md's formerly-tracked
# annotation-only-declaration gap, now fixed at the compiler level) -- but
# reading it before some later statement actually assigns it is a genuine
# "used before assignment" error, not a silently-wrong default value.
def f() -> None:
    value: str
    print(value)
