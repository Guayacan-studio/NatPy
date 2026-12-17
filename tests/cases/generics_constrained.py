# natpy-test: kind=case expect=run
# summary: PEP 695 constrained type parameters (`[T: (A, B)]`): a closed set of concrete type
#   arguments, checked at every instantiation site, monomorphized per member like any generic
# exercises: 01-type-system/generics.md (constrained type parameters)

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass
from natpy import value_type


@value_type
@dataclass(frozen=True)
class Vec2:
    x: float = 0.0
    y: float = 0.0

    def __add__(self, other: Vec2) -> Vec2:
        return Vec2(self.x + other.x, self.y + other.y)

    def __sub__(self, other: Vec2) -> Vec2:
        return Vec2(self.x - other.x, self.y - other.y)

    def __mul__(self, other: float) -> Vec2:
        return Vec2(self.x * other, self.y * other)


# ---- constrained_class ----

class KeyFrames[TVal: (float, Vec2)]:
    frames: list[tuple[float, TVal]]

    def __init__(self, frames: list[tuple[float, TVal]]) -> None:
        self.frames = frames

    def first(self) -> TVal:
        return self.frames[0][1]

    def at(self, t: float) -> TVal:
        for i in range(len(self.frames)):
            key_time, key_value = self.frames[i]
            if key_time >= t:
                if i == 0:
                    return key_value
                prev_time, prev_value = self.frames[i - 1]
                delta_value = key_value - prev_value
                progress = (t - prev_time) / (key_time - prev_time)
                return prev_value + delta_value * progress

        return self.frames[-1][1]


class FloatKeyFrames(KeyFrames[float]):
    def __init__(self, frames: list[tuple[float, float]]) -> None:
        super().__init__(frames)

    def mid(self) -> float:
        return self.at(0.5)


def test_constrained_class() -> None:
    kf: KeyFrames[float] = KeyFrames([(0.0, 10.0), (1.0, 20.0)])
    assert kf.first() == 10.0
    assert kf.at(0.5) == 15.0
    assert kf.at(0.0) == 10.0
    kv: KeyFrames[Vec2] = KeyFrames([(0.0, Vec2(0.0, 0.0)), (2.0, Vec2(4.0, 8.0))])
    assert kv.first() == Vec2(0.0, 0.0)
    assert kv.at(1.0) == Vec2(2.0, 4.0)
    assert kv.at(2.0) == Vec2(4.0, 8.0)
    sub = FloatKeyFrames([(0.0, 0.0), (1.0, 1.0)])
    assert sub.mid() == 0.5


# ---- constrained_function ----

def lerp[T: (float, Vec2)](a: T, b: T, t: float) -> T:
    return a + (b - a) * t


def test_constrained_function() -> None:
    assert lerp(0.0, 10.0, 0.25) == 2.5
    assert lerp(Vec2(0.0, 0.0), Vec2(2.0, 2.0), 0.5) == Vec2(1.0, 1.0)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_constrained_class, test_constrained_class.__name__)
    registry.add_test_method(test_constrained_function, test_constrained_function.__name__)
