# natpy-test: kind=error expect=error
# summary: a call through a Protocol bound cannot leave out a defaulted parameter ahead of a given argument: the default is
#   the one of the class that has the method, which the call does not know
# expect-error: this call leaves out parameter 'x' of 'Drawer.draw' ahead of another argument
from __future__ import annotations

from typing import Protocol


class Drawer(Protocol):
    def draw(self, x: int = 1, n: int = 3) -> int: ...


class Pen:
    def draw(self, x: int = 7, n: int = 3) -> int:
        return x * 10 + n


def run[T: Drawer](t: T) -> int:
    return t.draw(n=4)


def __main__() -> int:
    return run(Pen())
