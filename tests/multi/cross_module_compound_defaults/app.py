from __future__ import annotations
import lib
from lib import Base, Holder


def __main__() -> int:
    assert lib.f() == 521
    assert lib.f(7) == 721
    assert lib.f(1, c=[Base(), Base()]) == 122
    assert lib.g(a=2) == 2 + 2**30 - 1
    assert lib.g(b=1) == 2
    assert lib.h(b=5) == 2**30 + 4
    h = Holder(last=3)
    assert h.tag == 0
    assert len(h.items) == 1
    assert h.last == 3
    h2 = Holder(tag=1)
    assert len(h2.items) == 1
    assert h2.last == 8
    return 0
