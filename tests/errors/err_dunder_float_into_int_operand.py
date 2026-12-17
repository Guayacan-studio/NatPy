# natpy-test: kind=error expect=error
# summary: a float operand does not match a dunder's `int` parameter (mypy's
#          assignability) -- rejected instead of silently truncating in C++,
#          where CPython would run the dunder on the float
#          (operators-dunders.md §3)
# expect-error: no matching operator overload for 'Steps * float'
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type


@value_type
@dataclass(frozen=True)
class Steps:
    n: int

    def __mul__(self, k: int) -> Steps:
        return Steps(self.n * k)


def __main__() -> int:
    s = Steps(3) * 1.5
    print(s.n)
    return 0
