# Entry module: instantiates the imported constrained generic with each member of its set,
# and subclasses one instantiation.
from __future__ import annotations
from defs import KeyFrames, Vec2


class FloatKeyFrames(KeyFrames[float]):
    def __init__(self, start: float, end: float) -> None:
        super().__init__(start, end)

    def mid(self) -> float:
        return self.at(0.5)


def __main__() -> int:
    kf: KeyFrames[float] = KeyFrames(10.0, 20.0)
    assert kf.at(0.25) == 12.5
    kv: KeyFrames[Vec2] = KeyFrames(Vec2(0.0, 0.0), Vec2(4.0, 8.0))
    assert kv.at(0.5) == Vec2(2.0, 4.0)
    sub = FloatKeyFrames(0.0, 1.0)
    assert sub.mid() == 0.5
    return 0
