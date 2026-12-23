# natpy-test: kind=error expect=error
# summary: a Final name is not rebound by an augmented assignment, a walrus or a `for` target, whether it is a local or
#   the module variable a `global` names
# exercises: modules.md §8
# expect-error: cannot assign to Final name 'x'
# expect-error: cannot assign to Final name 'AUG'
# expect-error: cannot assign to Final name 'WALRUS'
# expect-error: cannot assign to Final name 'LOOP'
from __future__ import annotations
from typing import Final

AUG: Final[str] = "a"
WALRUS: Final[int] = 1
LOOP: Final[int] = 1


def rebind() -> None:
    global AUG, WALRUS, LOOP
    AUG += "b"
    print((WALRUS := 2))
    for LOOP in [1, 2]:
        pass


def __main__() -> int:
    x: Final[int] = 10
    x += 1
    return 0
