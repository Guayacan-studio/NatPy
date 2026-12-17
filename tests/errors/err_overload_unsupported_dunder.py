# natpy-test: kind=error expect=error
# summary: only the binary operator dunders (and, since unions.md's overload-
#          sugar redesign, the item-access dunders and __init__) can be
#          @overload-declared -- __len__ is still reached through a protocol
#          that binds one fixed signature (functions-and-calls.md §11)
# expect-error: only the binary operator dunders (and ordinary methods, functions, and the item-access/__init__ dunders) can be overloaded
from __future__ import annotations

from typing import overload


class Grid:
    cells: list[int]

    def __init__(self) -> None:
        self.cells = [1, 2, 3]

    @overload
    def __len__(self, extra: int) -> int: ...
    @overload
    def __len__(self, extra: str) -> int: ...
    def __len__(self, extra: int | str) -> int:
        if isinstance(extra, str):
            return len(extra)
        return len(self.cells) + extra


def __main__() -> int:
    g = Grid()
    print(len(g))
    return 0
