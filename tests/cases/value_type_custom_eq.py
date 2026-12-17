# natpy-test: kind=case expect=run
# summary: @value_type classes with a hand-written __eq__/__hash__ take
#   priority over the auto-derived field-wise operator== -- the fix for
#   known-gaps.md gap 9 ("no way to exclude a @value_type field from the
#   auto-generated structural equality/constructor"), whose actual root
#   cause turned out to be narrower than the gap's own writeup: the
#   emit_header.cpp `has_explicit_eq` guard already skipped auto-generation
#   correctly for the ordinary (eq=True, the default) case -- the real bug
#   was in checker.cpp's static type-check for `==`/`!=`, which rejected the
#   comparison outright for *any* `@dataclass(eq=False)` value type,
#   including one that supplies its own `__eq__` (see test_eq_false_with_
#   custom_eq below).
# exercises: 01-type-system/value-vs-reference.md §2; dataclass equality
#   (03-semantics/operators-dunders.md)

from __future__ import annotations

from dataclasses import dataclass
from natpy import value_type

from test_registry import ITestRegistry


# ---- Point: the exact repro from known-gaps.md gap 9 ----
# A custom __eq__ that deliberately ignores `y` -- proves the *custom*
# comparison runs (not the auto-generated field-wise one, which would
# require both x and y to match).
@value_type
@dataclass(frozen=True)
class Point:
    x: int
    y: int

    def __eq__(self, other: Point) -> bool:
        return self.x == other.x


def test_point_custom_eq_ignores_y() -> None:
    a: Point = Point(1, 2)
    b: Point = Point(1, 999)
    # Auto-generated field-wise equality would say False (y differs) --
    # the custom __eq__ (x-only) must be what actually runs.
    assert a == b


def test_point_custom_eq_still_checks_x() -> None:
    a: Point = Point(1, 2)
    c: Point = Point(2, 2)
    assert a != c


# ---- NeverEqual: the opposite direction ----
# Identical field values, but the custom __eq__ unconditionally returns
# False. The auto-generated field-wise operator== would say these two
# instances are equal (same v) -- proving the custom logic (not the
# auto-derived one) is really what runs, in the other direction from Point.
@value_type
@dataclass(frozen=True)
class NeverEqual:
    v: int

    def __eq__(self, other: NeverEqual) -> bool:
        return False


def test_never_equal_overrides_structural_match() -> None:
    a: NeverEqual = NeverEqual(5)
    b: NeverEqual = NeverEqual(5)
    assert not (a == b)
    assert a != b


# ---- HashKey: custom __eq__ AND custom __hash__ together, as a dict/set key ----
# Both compare/hash by `x` only, ignoring `y` -- proves both dunders are
# respected together when the type is actually used the way a custom-eq
# value type is meant to be used: as a dict/set key.
@value_type
@dataclass(frozen=True)
class HashKey:
    x: int
    y: int

    def __eq__(self, other: HashKey) -> bool:
        return self.x == other.x

    def __hash__(self) -> int:
        return self.x


def test_hashkey_eq_and_hash_together() -> None:
    d: dict[HashKey, int] = {}
    d[HashKey(1, 2)] = 100
    # Same `x` (=1), different `y` -- same hash bucket, equal per custom
    # __eq__, so this overwrites the previous entry rather than adding one.
    d[HashKey(1, 999)] = 200
    assert len(d) == 1
    assert d[HashKey(1, 0)] == 200

    s: set[HashKey] = set()
    s.add(HashKey(1, 2))
    s.add(HashKey(1, 999))
    assert len(s) == 1
    assert HashKey(1, 42) in s

    # A genuinely different key (different x) is distinct.
    s.add(HashKey(2, 2))
    assert len(s) == 2


# ---- Vec2: no custom __eq__ at all -- must not regress ordinary auto-derived
# structural, field-wise equality. ----
@value_type
@dataclass(frozen=True)
class Vec2:
    x: int
    y: int


def test_vec2_structural_equality_regression() -> None:
    a: Vec2 = Vec2(1, 2)
    b: Vec2 = Vec2(1, 2)
    c: Vec2 = Vec2(1, 3)
    assert a == b
    assert a != c


# ---- EqFalsePoint: @dataclass(eq=False) *combined with* a custom __eq__ ----
# eq=False's job is only to suppress the *auto-generated* comparison -- it
# must not conflict with a class that supplies its own __eq__ instead. This
# is exactly the checker.cpp bug this fix addresses: before the fix, the
# mere presence of `eq=False` made checker.cpp reject `==` outright, even
# though this class defines its own `__eq__`.
@value_type
@dataclass(frozen=True, eq=False)
class EqFalsePoint:
    x: int
    y: int

    def __eq__(self, other: EqFalsePoint) -> bool:
        return self.x == other.x


def test_eq_false_with_custom_eq() -> None:
    a: EqFalsePoint = EqFalsePoint(1, 2)
    b: EqFalsePoint = EqFalsePoint(1, 999)
    c: EqFalsePoint = EqFalsePoint(2, 2)
    assert a == b
    assert a != c


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_point_custom_eq_ignores_y, test_point_custom_eq_ignores_y.__name__)
    registry.add_test_method(test_point_custom_eq_still_checks_x, test_point_custom_eq_still_checks_x.__name__)
    registry.add_test_method(test_never_equal_overrides_structural_match,
                              test_never_equal_overrides_structural_match.__name__)
    registry.add_test_method(test_hashkey_eq_and_hash_together, test_hashkey_eq_and_hash_together.__name__)
    registry.add_test_method(test_vec2_structural_equality_regression,
                              test_vec2_structural_equality_regression.__name__)
    registry.add_test_method(test_eq_false_with_custom_eq, test_eq_false_with_custom_eq.__name__)
