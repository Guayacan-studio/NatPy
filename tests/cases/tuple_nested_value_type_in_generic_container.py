# natpy-test: kind=case expect=run
# summary: A `@value_type` class (stdlib `datetime.timedelta`, and a user `@value_type`
#   dataclass) paired with a generic class's own opaque type parameter inside a
#   `tuple[...]` nested in a `Sequence[...]`/`list[...]` field/param -- regression for
#   a real game's keyframe_animation_base.py port: the ResolvedType-only path
#   (cpp_storage_type's nested-generic-arg helpers) used to lose the AnnotationContext
#   for header-spliced generic-class bodies, so `guess_category_of` fell back to
#   Reference and wrongly rendered `Ref<timedelta>`/`Ref<Vec2>` in a constructor
#   parameter whose field declaration (the AST-walking path) rendered the same type
#   correctly unwrapped -- a ctor-vs-field type mismatch.
# exercises: 01-type-system/generics.md, 01-type-system/value-vs-reference.md,
#   02-runtime-library/tuple.md

from __future__ import annotations
from datetime import timedelta
from typing import Sequence
from dataclasses import dataclass
from natpy import value_type
from test_registry import ITestRegistry


@value_type
@dataclass(frozen=True)
class Vec2:
    x: float = 0.0
    y: float = 0.0

    def __add__(self, other: Vec2) -> Vec2:
        return Vec2(self.x + other.x, self.y + other.y)


# ---- plain_unconstrained_generic ----
# Unconstrained `class Box[T]` -- the minimal repro: no constrained-typevar machinery
# involved at all, just an ordinary generic class with a stdlib value type nested in a
# tuple alongside the class's own opaque `T`.


class Box[T]:
    frames: Sequence[tuple[timedelta, T]]

    def __init__(self, frames: Sequence[tuple[timedelta, T]]) -> None:
        self.frames = frames

    def at(self, t: timedelta) -> T:
        for i in range(len(self.frames)):
            key_time, key_value = self.frames[i]
            if key_time >= t:
                return key_value

        return self.frames[-1][1]


def test_box_float() -> None:
    b: Box[float] = Box([(timedelta(seconds=1), 1.0), (timedelta(seconds=2), 2.0)])
    assert b.at(timedelta(seconds=1)) == 1.0
    assert b.at(timedelta(seconds=2)) == 2.0


def test_box_value_type_dataclass() -> None:
    b: Box[Vec2] = Box([(timedelta(seconds=1), Vec2(1.0, 2.0)), (timedelta(seconds=2), Vec2(3.0, 4.0))])
    assert b.at(timedelta(seconds=1)) == Vec2(1.0, 2.0)
    assert b.at(timedelta(seconds=2)) == Vec2(3.0, 4.0)


# ---- constrained_generic ----
# The real a real game shape: a PEP 695 constrained type parameter, so the tuple's second
# element is either a primitive or a `@value_type` dataclass depending on instantiation.


class KeyFrames[TVal: (float, Vec2)]:
    frames: list[tuple[timedelta, TVal]]

    def __init__(self, frames: list[tuple[timedelta, TVal]]) -> None:
        self.frames = frames

    def first(self) -> TVal:
        return self.frames[0][1]


def test_constrained_keyframes_float() -> None:
    kf: KeyFrames[float] = KeyFrames([(timedelta(seconds=1), 1.0)])
    assert kf.first() == 1.0


def test_constrained_keyframes_vec2() -> None:
    kf: KeyFrames[Vec2] = KeyFrames([(timedelta(seconds=1), Vec2(5.0, 6.0))])
    assert kf.first() == Vec2(5.0, 6.0)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_box_float, test_box_float.__name__)
    registry.add_test_method(test_box_value_type_dataclass, test_box_value_type_dataclass.__name__)
    registry.add_test_method(test_constrained_keyframes_float, test_constrained_keyframes_float.__name__)
    registry.add_test_method(test_constrained_keyframes_vec2, test_constrained_keyframes_vec2.__name__)
