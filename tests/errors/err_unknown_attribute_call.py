# natpy-test: kind=error expect=error
# summary: calling a method a class does not declare anywhere along its base chain is a
#          compile-time AttributeError, not an unknown-member error from the C++ backend
# expect-error: object has no attribute 'flurb'
from __future__ import annotations


class HasOnlyOne:
    def one(self) -> int:
        return 1


def __main__() -> int:
    values: list[int] = [1, 2]
    values.flurb(3)
    HasOnlyOne().flurb()
    return 0
