# Entry module: `FloatBox` and `Vec2Box` subscript the imported generic class with a
# primitive and a `@value_type` dataclass respectively, in their own base-class list.
from __future__ import annotations
from defs import Box, Vec2


class FloatBox(Box[float]):
    def __init__(self, value: float) -> None:
        super().__init__(value)


class Vec2Box(Box[Vec2]):
    def __init__(self, value: Vec2) -> None:
        super().__init__(value)


def __main__() -> int:
    fb: FloatBox = FloatBox(3.5)
    assert fb.get() == 3.5
    vb: Vec2Box = Vec2Box(Vec2(1.0, 2.0))
    v: Vec2 = vb.get()
    assert v.x == 1.0
    assert v.y == 2.0
    return 0
