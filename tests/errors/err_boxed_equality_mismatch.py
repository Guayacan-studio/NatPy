# natpy-test: kind=error expect=error error-stage=check
# summary: comparing a statically object-typed operand against a concrete value type with == is a compile-time error
# expect-error: object
from __future__ import annotations


def consume(o: object) -> bool:
    x: int = 5
    return o == x
