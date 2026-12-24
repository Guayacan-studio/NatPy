# natpy-test: kind=error expect=error error-stage=check
# summary: an object is no value of a type parameter, on its own or in a tuple
# expect-error: 'object' is not assignable to 'T'
from __future__ import annotations


def g[T](a: T, o: object) -> T:
    return o


def __main__() -> int:
    return 0
