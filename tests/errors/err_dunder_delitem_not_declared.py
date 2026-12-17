# natpy-test: kind=error expect=error
# summary: 'del obj[key]' against a user class that does not define
#          __delitem__ is a compile-time error (dunder-methods.md §7) --
#          subscript deletion is opt-in per class, mirroring
#          __getitem__/__setitem__
# expect-error: does not define '__delitem__'
from __future__ import annotations


class NoDelItem:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def __main__() -> int:
    n: NoDelItem = NoDelItem(1)
    del n[0]
    return 0
