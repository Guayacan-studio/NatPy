# natpy-test: kind=case expect=run
# summary: @dataclass(init=False) on a @value_type class lets the class declare
#   its own CPython-shaped `def __init__(self, ...)` -- positional + keyword
#   params with native defaults -- which becomes the flat C++ struct's
#   constructor. The mechanical field constructor is suppressed; the user body
#   assigns every stored field. Cython could not give a value type an
#   arbitrary constructor; NatPy can.
# note: `frozen=True` is deliberately omitted here. Under NatPy `@value_type`
#   already makes the struct immutable (no setters are emitted); under CPython
#   a *frozen* dataclass whose hand-written __init__ does `self.x = ...` raises
#   FrozenInstanceError (it would need `object.__setattr__`), which would break
#   the differential oracle. The stdlib datetime value types keep `frozen=True`
#   and are covered by their own native-only fixture.
# exercises: 01-type-system/value-vs-reference.md §2a; 01-type-system/
#   classes-inheritance.md §5

from __future__ import annotations

from dataclasses import dataclass
from natpy import value_type

from test_registry import ITestRegistry


# ---- Duration: one stored field, ctor computes it from 3 components ----
@value_type
@dataclass(init=False)
class Duration:
    ms: int

    def __init__(self, hours: int = 0, minutes: int = 0, seconds: int = 0) -> None:
        self.ms = ((hours * 60 + minutes) * 60 + seconds) * 1000

    def as_seconds(self) -> int:
        return self.ms // 1000


def test_duration_all_defaults() -> None:
    d: Duration = Duration()
    assert d.ms == 0


def test_duration_positional() -> None:
    d: Duration = Duration(1, 2, 3)
    assert d.ms == 3723 * 1000
    assert d.as_seconds() == 3723


def test_duration_keyword_out_of_order() -> None:
    d: Duration = Duration(seconds=30, hours=1)
    assert d.ms == 3630 * 1000


def test_duration_partial_positional() -> None:
    d: Duration = Duration(2)
    assert d.ms == 7200 * 1000


# ---- Vec2: two stored fields, ctor assigns both directly ----
@value_type
@dataclass(init=False)
class Vec2:
    x: float
    y: float

    def __init__(self, x: float = 0.0, y: float = 0.0) -> None:
        self.x = x
        self.y = y

    def norm_sq(self) -> float:
        return self.x * self.x + self.y * self.y


def test_vec2_construct_and_method() -> None:
    v: Vec2 = Vec2(3.0, 4.0)
    assert v.norm_sq() == 25.0


def test_vec2_default() -> None:
    v: Vec2 = Vec2()
    assert v.norm_sq() == 0.0


# ---- Temperature: validation (ValueError) inside __init__ ----
@value_type
@dataclass(init=False)
class Temperature:
    millikelvin: int

    def __init__(self, celsius: float) -> None:
        mk: int = round((celsius + 273.15) * 1000)
        if mk < 0:
            raise ValueError("below absolute zero")
        self.millikelvin = mk


def test_temperature_ok() -> None:
    t: Temperature = Temperature(0.0)
    assert t.millikelvin == 273150


def test_temperature_rejects_below_absolute_zero() -> None:
    raised: bool = False
    try:
        Temperature(-500.0)
    except ValueError:
        raised = True
    assert raised


# ---- auto-derived eq still comes from the field list ----
def test_structural_equality_still_generated() -> None:
    a: Vec2 = Vec2(1.0, 2.0)
    b: Vec2 = Vec2(1.0, 2.0)
    c: Vec2 = Vec2(1.0, 9.0)
    assert a == b
    assert a != c


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_duration_all_defaults, test_duration_all_defaults.__name__)
    registry.add_test_method(test_duration_positional, test_duration_positional.__name__)
    registry.add_test_method(test_duration_keyword_out_of_order, test_duration_keyword_out_of_order.__name__)
    registry.add_test_method(test_duration_partial_positional, test_duration_partial_positional.__name__)
    registry.add_test_method(test_vec2_construct_and_method, test_vec2_construct_and_method.__name__)
    registry.add_test_method(test_vec2_default, test_vec2_default.__name__)
    registry.add_test_method(test_temperature_ok, test_temperature_ok.__name__)
    registry.add_test_method(test_temperature_rejects_below_absolute_zero,
                              test_temperature_rejects_below_absolute_zero.__name__)
    registry.add_test_method(test_structural_equality_still_generated,
                              test_structural_equality_still_generated.__name__)
