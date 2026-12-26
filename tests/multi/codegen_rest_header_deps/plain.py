from __future__ import annotations
from lib import Item, Limits, Oops
from natpy import __inline__


class Holder:
    l: Limits
    o: Oops | None
    i: Item
    n: None

    def __init__(self, l: Limits, i: Item) -> None:
        self.l = l
        self.o = None
        self.i = i
        self.n = None

    def fail(self, o: Oops) -> None:
        self.o = o

    @__inline__
    def pick(self, k: int | str) -> Item:
        return self.i


def none(x: None) -> None:
    pass


@__inline__
def both(k: int | str, i: Item) -> int:
    return i.n


NOTHING: None = None
