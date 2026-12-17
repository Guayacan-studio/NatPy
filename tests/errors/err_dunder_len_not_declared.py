# natpy-test: kind=error expect=error
# summary: calling len() on a user class that does not define __len__ is a
#          compile-time error (dunder-methods.md §7), not a raw/opaque
#          C++ compiler error
# expect-error: len() argument must be a builtin container or a class defining '__len__'
from __future__ import annotations


class NoLen:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def __main__() -> int:
    n: NoLen = NoLen(1)
    x: int = len(n)
    return x
