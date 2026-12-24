# `cross_module_constrained_generic`: a constrained generic class (`[TVal: (float, Vec2)]`,
# generics.md §6) defined here and instantiated from the entry module, so the constraint set
# round-trips through the .ntpi interface (ResolvedTypeParam::constraints) and
# ExternalClassInfo::type_param_constraints.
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


class KeyFrames[TVal: (float, Vec2)]:
    start: TVal
    end: TVal

    def __init__(self, start: TVal, end: TVal) -> None:
        self.start = start
        self.end = end

    def at(self, t: float) -> TVal:
        return self.start + (self.end - self.start) * t


# The defaults of an imported class (PEP 696) reach its importer the same way.
class Slot[V, K = int]:
    value: V
    keys: list[K]

    def __init__(self, value: V) -> None:
        self.value = value
        self.keys = []


class Pair[A = int, B = str]:
    first: list[A]
    second: list[B]

    def __init__(self) -> None:
        self.first = []
        self.second = []
