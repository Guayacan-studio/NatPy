# natpy-test: kind=error expect=error error-stage=check
# summary: ordering an unbounded type parameter with `<` is a compile-time error -- only its bound (or constraint set) can give it an ordering
# expect-error: '__lt__' is not available on type parameter 'T'
from __future__ import annotations


def biggest[T](items: list[T]) -> T:
    best = items[0]
    for x in items:
        if x > best:
            best = x
    return best
