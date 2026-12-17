from __future__ import annotations

from defs import Box as B
from defs import Pair as P


class IntBox(B[int]):
    def doubled(self) -> int:
        return self.get() * 2


def unwrap(b: B[int]) -> int:
    return b.get()


def __main__() -> int:
    x: B[int] = B[int](1)
    assert x.get() == 1 and unwrap(x) == 1
    s = B[str]("s")
    assert s.get() == "s"
    ib = IntBox(21)
    assert ib.doubled() == 42 and unwrap(ib) == 21
    as_box: B[int] = ib
    assert as_box.get() == 21
    obj: object = ib
    assert isinstance(obj, IntBox)
    other: object = s
    assert not isinstance(other, IntBox)
    p: P[str, int] = P[str, int]("k", 2)
    assert p.key == "k" and p.val == 2
    return 0
