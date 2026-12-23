# Entry module: instantiates the imported constrained generic with each member of its set,
# and subclasses one instantiation.
from __future__ import annotations
from defs import KeyFrames, Pair, Slot, Vec2


class FloatKeyFrames(KeyFrames[float]):
    def __init__(self, start: float, end: float) -> None:
        super().__init__(start, end)

    def mid(self) -> float:
        return self.at(0.5)


def fill(pair: Pair) -> int:
    pair.first.append(1)
    pair.second.append("x")
    return len(pair.first) + len(pair.second)


def __main__() -> int:
    slot = Slot[str]("a")
    whole: Slot[str, int] = slot
    whole.keys.append(3)
    assert (slot.value, slot.keys) == ("a", [3])
    assert fill(Pair[int]()) + fill(Pair()) == 4
    kf: KeyFrames[float] = KeyFrames(10.0, 20.0)
    assert kf.at(0.25) == 12.5
    kv: KeyFrames[Vec2] = KeyFrames(Vec2(0.0, 0.0), Vec2(4.0, 8.0))
    assert kv.at(0.5) == Vec2(2.0, 4.0)
    sub = FloatKeyFrames(0.0, 1.0)
    assert sub.mid() == 0.5
    return 0
