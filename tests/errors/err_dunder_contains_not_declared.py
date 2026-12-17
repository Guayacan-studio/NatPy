# natpy-test: kind=error expect=error
# summary: using 'in' against a user class that does not define
#          __contains__ is a compile-time error (dunder-methods.md §7), not
#          a raw/opaque C++ compiler error
# expect-error: 'in' requires a builtin container or a class defining '__contains__'
from __future__ import annotations


class NoContains:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def __main__() -> int:
    n: NoContains = NoContains(1)
    found: bool = 1 in n
    return 0
