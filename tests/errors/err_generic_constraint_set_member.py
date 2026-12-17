# natpy-test: kind=error expect=error error-stage=check
# summary: an operator must be available on EVERY type in a constraint set, not just one -- `str` has no `-`
# expect-error: '__sub__' is not available on every type in the constraint set of 'T'
from __future__ import annotations


def difference[T: (int, str)](a: T, b: T) -> T:
    return a - b
