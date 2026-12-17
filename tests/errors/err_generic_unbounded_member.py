# natpy-test: kind=error expect=error error-stage=check
# summary: reading a member off an unbounded type parameter is a compile-time error -- an unbounded `T` is checked the way `object` is
# expect-error: 'area' is not available on type parameter 'T'
from __future__ import annotations


def total_area[T](shapes: list[T]) -> float:
    acc = 0.0
    for s in shapes:
        acc = acc + s.area()
    return acc
