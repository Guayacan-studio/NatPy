# natpy-test: kind=error expect=error
# summary: a tuple-target assignment whose target count doesn't match the
#          RHS tuple literal's arity is rejected
# exercises: 02-runtime-library/tuple.md
# expect-error: cannot unpack 3 tuple value(s) into 2 target(s)
from __future__ import annotations


def f() -> None:
    a: int = 0
    b: int = 0
    a, b = 1, 2, 3
