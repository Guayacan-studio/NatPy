from __future__ import annotations

import decorators
import lib
import pkg
import pkg.inner.deep
import pkg.other


class Square:
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    def __lt__(self, o: Square) -> bool:
        return self.side < o.side


def __main__() -> int:
    a = lib.nope
    b = lib.Row
    c = lib.Pairs
    d = lib.logged
    e = decorators.logged
    f = lib.uint8_t
    g = pkg.inner
    h = pkg.inner.deep
    i = lib.__nope
    j = lib.deepcopy
    k = lib.asdict
    n = lib.narrow
    del lib.narrow
    m = pkg.other
    print([lib.Square(1)] < [Square(1)])
    return 0
