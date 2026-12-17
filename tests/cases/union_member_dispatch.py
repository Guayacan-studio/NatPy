# natpy-test: kind=case expect=run
# summary: union-param overload expansion needs no narrowing at all (unions.md):
#   reading a field, calling a property/method, or applying an operator on a
#   union parameter compiles straight through, because each expansion's body
#   is checked against that one expansion's own concrete (non-union) copy of
#   the parameter -- fields of two dataclasses and of two plain classes,
#   a property and a method with per-arm return types, a subclass member
#   dispatched before its base, a `Vector2I | Vector2F` value-type pair whose
#   `x`/`y` reads are added and compared and returned as `float` (also
#   through comparison chains and `floor`), and a nullable union read after
#   `is not None`
# exercises: 01-type-system/unions.md, functions-and-calls.md §11
from __future__ import annotations

import math
from dataclasses import dataclass
from math import floor

from natpy import value_type
from test_registry import ITestRegistry


@dataclass
class KeyUp:
    key: int
    mod: int


@dataclass
class KeyDown:
    key: int
    mod: int
    repeat: bool


class A:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    @property
    def label(self) -> str:
        return "a" + str(self.x)

    def scaled(self, k: int) -> int:
        return self.x * k


class B:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x

    @property
    def label(self) -> str:
        return "b" + str(self.x)

    def scaled(self, k: int) -> float:
        return self.x * k + 0.5


class Base:
    def name(self) -> str:
        return "base"


class Derived(Base):
    def name(self) -> str:
        return "derived"


class Other:
    def name(self) -> str:
        return "other"


@value_type
@dataclass(frozen=True)
class Vector2I:
    x: int = 0
    y: int = 0


@value_type
@dataclass(frozen=True)
class Vector2F:
    x: float = 0.0
    y: float = 0.0


def get_mod(e: KeyUp | KeyDown) -> int:
    return e.mod


def get_x(v: A | B) -> int:
    return v.x


def label_of(u: A | B) -> str:
    return u.label


def scaled_of(u: A | B, k: int) -> float:
    return u.scaled(k)


def sum_xy(v: Vector2I | Vector2F) -> float:
    return v.x + v.y


def left_of(v: Vector2I | Vector2F, limit: int) -> bool:
    return v.x < limit


def inside(v: Vector2I | Vector2F, lo: int, hi: int) -> bool:
    return lo <= v.x < hi and lo <= v.y < hi


def cell(v: Vector2I | Vector2F) -> tuple[int, int]:
    return floor(v.x), math.floor(v.y)


def describe(o: Derived | Other | Base) -> str:
    return o.name()


def maybe_mod(e: KeyUp | KeyDown | None) -> int:
    if e is not None:
        return e.mod
    return -1


def test_field_reads() -> None:
    assert get_mod(KeyUp(1, 2)) == 2
    assert get_mod(KeyDown(1, 3, True)) == 3
    assert get_x(A(4)) == 4
    assert get_x(B(5)) == 5
    assert maybe_mod(KeyDown(0, 9, False)) == 9
    assert maybe_mod(None) == -1


def test_properties_and_methods() -> None:
    assert label_of(A(1)) == "a1"
    assert scaled_of(A(1), 3) == 3.0
    assert label_of(B(2)) == "b2"
    assert scaled_of(B(2), 2) == 4.5
    assert describe(Derived()) == "derived"
    assert describe(Other()) == "other"
    assert describe(Base()) == "base"


def test_value_union_arithmetic() -> None:
    assert sum_xy(Vector2I(1, 2)) == 3.0
    assert sum_xy(Vector2F(1.5, 2.0)) == 3.5
    assert left_of(Vector2I(1, 2), 2)
    assert not left_of(Vector2F(2.5, 0.0), 2)
    assert inside(Vector2I(1, 2), 0, 3)
    assert not inside(Vector2F(1.5, 3.5), 0, 3)
    assert cell(Vector2F(1.5, -0.5)) == (1, -1)
    assert cell(Vector2I(4, 5)) == (4, 5)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_field_reads, test_field_reads.__name__)
    registry.add_test_method(test_properties_and_methods, test_properties_and_methods.__name__)
    registry.add_test_method(test_value_union_arithmetic, test_value_union_arithmetic.__name__)
