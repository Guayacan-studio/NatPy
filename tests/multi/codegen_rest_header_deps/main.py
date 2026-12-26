from __future__ import annotations

from closed import Closed
from lib import Item, Limits, Oops
from opened import Open

from plain import Holder, both, none, NOTHING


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
    ) == (5, 8, 2147483647, 3, 3, 4)
    assert h.n is None and NOTHING is None
    return 0
