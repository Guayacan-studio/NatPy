from __future__ import annotations

from typing import final

from state import Label, board


# Not the stdlib's `array.array`: an item read runs this method.
@final
class array:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __getitem__(self, i: int) -> int:
        board.label = Label("item")
        return self.n + i

    def __setitem__(self, i: int, v: int) -> None:
        board.label = Label("new")
        self.n = v - i


# Another class of the module named like the stdlib's.
@final
class Grid:
    n: int

    def __init__(self) -> None:
        self.n = 1

    def __getitem__(self, i: int) -> int:
        board.label = Label("grid")
        return self.n + i


def make(n: int) -> array:
    return array(n)
