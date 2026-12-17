# natpy-test: kind=error expect=error error-stage=check
# summary: a field whose empty state is a sentinel no read may observe (a non-nullable reference,
#   here `str`) must be assigned on every path through `__init__` (classes-inheritance.md §4a).
#   Assigning it in only one arm of an `if` leaves the other path holding a null handle, which
#   crashes on dereference rather than reading a defined value.
# exercises: 01-type-system/classes-inheritance.md §4a
# expect-error: is not assigned on every path through '__init__'
from __future__ import annotations


class PartiallyInitialized:
    # Not flagged: `count`'s empty state is a real `0`, and `maybe`'s is `None` --
    # both legitimate values of their own type, per §4a's deterministic-empty-state rule.
    count: int
    maybe: str | None
    name: str

    def __init__(self, flag: bool) -> None:
        self.count = 0
        if flag:
            self.name = "yes"


def __main__() -> int:
    p = PartiallyInitialized(True)
    print(p.name)
    return 0
