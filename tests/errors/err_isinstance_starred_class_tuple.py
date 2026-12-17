# natpy-test: kind=error expect=error error-stage=check
# summary: a `*classes` entry in isinstance()'s class tuple names no class statically -- rejected, not silently dropped
# expect-error: isinstance()'s class tuple cannot contain a '*' unpacking entry
from __future__ import annotations


class A:
    pass


class B(A):
    pass


def __main__() -> int:
    classes = (B,)
    return 1 if isinstance(A(), (A, *classes)) else 0
