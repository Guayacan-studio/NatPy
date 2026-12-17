# natpy-test: kind=error expect=error
# summary: divmod() on a class operand dispatches __divmod__/__rdivmod__ like
#          CPython -- __floordiv__/__mod__ alone do not make a class
#          divmod()-able (operators-dunders.md §5)
# expect-error: no matching operator overload for 'Steps divmod Steps'
from __future__ import annotations


class Steps:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __floordiv__(self, other: Steps) -> int:
        return self.n // other.n

    def __mod__(self, other: Steps) -> Steps:
        return Steps(self.n % other.n)


def __main__() -> int:
    q, r = divmod(Steps(7), Steps(2))
    print(q)
    return 0
