# natpy-test: kind=error expect=error error-stage=check
# summary: an un-narrowed `T | None` value passed to a non-nullable method parameter is a compile-time error
# expect-error: non-nullable parameter 'x' of type 'int'
from __future__ import annotations


class C:
    def twice(self, x: int) -> int:
        return x * 2


def f(n: int | None) -> int:
    return C().twice(n)
