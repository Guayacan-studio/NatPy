# natpy-test: kind=error expect=error
# summary: an empty list literal with no resolvable annotation anywhere has no element-type information and is rejected
# expect-error: cannot infer element type
from __future__ import annotations


# An empty list literal (`[]`) carries no element-type information of its
# own -- exactly like CPython's own static checkers (mypy/pyright), NatPy
# infers it purely from context: a direct `list[int]` annotation, or one
# reached through a `type` alias chain. A bare `x = []` with no annotation
# anywhere gives the checker no such context, so this must be a compile-time
# error rather than a silently guessed/degraded C++ element type.
def f() -> int:
    x = []
    return len(x)
