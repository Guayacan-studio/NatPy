from __future__ import annotations

import shapes
from shapes import Stub as S
from shapes import Tagged


class Wide(Tagged):
    extra: int

    def __init__(self, x: int | str, extra: int) -> None:
        super().__init__(x)
        self.extra = extra


def __main__() -> int:
    t = Tagged()
    assert t.kind == "str" and t.number == 4
    assert Tagged(9).kind == "int"
    assert shapes.Tagged("ab").number == 2
    assert S(2).value == "n2"
    assert S("a", "b").value == "ab"
    assert shapes.Stub(5).value == "n5"
    w = Wide("xyz", 1)
    assert w.number == 3 and w.extra == 1
    assert Wide(8, 2).kind == "int"
    return 0
