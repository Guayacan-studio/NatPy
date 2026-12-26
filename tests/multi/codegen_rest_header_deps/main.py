from __future__ import annotations

from bounded import kind
from closed import Closed
from lib import Item, Limits, Oops
from opened import Open
from parted import Later, Parted
from shut import After, Shut

from plain import Holder, both, none, NOTHING


class At:
    def __add__(self, o: Item) -> int:
        return o.n

    def __mod__(self, o: Item) -> int:
        return o.n


def __main__() -> int:
    h = Holder(Limits(), Item(3))
    h.fail(Oops(4))
    none(None)
    o = h.o
    assert (
        Open(Item(1)).get(),
        Closed(Item(2)).get(),
        h.l.n,
        h.pick("a").n,
        both(1, h.i),
        o is not None and o.code,
        Shut(Item(1)).get(),
        After(Item(7)).i.n,
        Parted(Item(1)).get(),
        Later(Item(8)).i.n,
    ) == (5, 8, 2147483647, 3, 3, 4, 6, 7, 7, 8)
    assert kind(At()) == 1
    assert h.n is None and NOTHING is None
    return 0
