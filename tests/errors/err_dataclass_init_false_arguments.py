# natpy-test: kind=error expect=error
# summary: an `init=False` field is no constructor parameter and no `replace()` keyword, a frozen dataclass's
#   `__post_init__` assigns no field, as in CPython
# exercises: 01-type-system/dataclasses.md §6a
# expect-error: field 's' is declared with init=False, it cannot be specified with replace()
# expect-error: too many positional arguments to 'Item'
# expect-error: cannot assign to field 'a': 'Cold' is a frozen dataclass
from __future__ import annotations

from dataclasses import dataclass, field, replace


@dataclass
class Item:
    a: int
    s: str = field(init=False)

    def __post_init__(self) -> None:
        self.s = str(self.a)


@dataclass(frozen=True)
class Cold:
    a: int

    def __post_init__(self) -> None:
        self.a = 3


def __main__() -> int:
    i = Item(1)
    j = replace(i, s="q")
    k = Item(1, "x")
    return 0
