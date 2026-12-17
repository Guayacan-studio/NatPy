# natpy-test: kind=error expect=error error-stage=check
# summary: a constrained generic free function (`def lerp[T: (float, Vec2)]`, generics.md §6)
#   called with arguments that infer `T` outside its set (`str`, which fits no member -- an
#   `int` would bind the `float` member, mypy's rule) is a compile-time error naming the
#   admissible set, reported at the call rather than left to the C++ requires clause
# exercises: sema/checker.cpp's infer_generic_return_type constrained-set check
# expect-error: type argument 'str' is not a member of the constraint set of type parameter 'T' of 'lerp' -- must be one of (float, Vec2)
from __future__ import annotations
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


def lerp[T: (float, Vec2)](a: T, b: T, t: float) -> T:
    return a + (b - a) * t


def __main__() -> int:
    v = lerp("a", "b", 0.5)
    return 0
