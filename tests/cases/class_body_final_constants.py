# natpy-test: kind=case expect=run
# summary: class-body `Final[T]` constants (`class Colors: gray: Final[Color] = Color(...)`) lowering to real C++ `static inline const` class members, read as `Colors.gray`
# exercises: 01-type-system/final-constants.md, 01-type-system/value-vs-reference.md, 01-type-system/classes-inheritance.md

from __future__ import annotations
from dataclasses import dataclass
from typing import Final
from natpy import value_type
from test_registry import ITestRegistry


@value_type
@dataclass(frozen=True)
class class_const__Color:
    r: float = 0.0
    g: float = 0.0
    b: float = 0.0
    a: float = 1.0


@value_type
@dataclass(frozen=True)
class class_const__Point:
    x: int
    y: int


# The motivating shape: an "enum of rich values" that an ordinary `Enum`
# cannot express (a NatPy enum member must be an int/str literal). Each
# constant is a real `static inline const` member of `Colors`, built once
# from literal arguments -- not per-instance storage, and not a lazily
# initialized module variable.
class class_const__Colors:
    gray: Final[class_const__Color] = class_const__Color(0.5, 0.5, 0.5, 1.0)
    white: Final[class_const__Color] = class_const__Color(1.0, 1.0, 1.0, 1.0)
    black: Final[class_const__Color] = class_const__Color(0.0, 0.0, 0.0, 1.0)
    red: Final[class_const__Color] = class_const__Color(1.0, 0.0, 0.0, 1.0)


# Scalar-typed class constants go down the same path.
class class_const__Limits:
    max_items: Final[int] = 1073741823
    epsilon: Final[float] = 0.5
    enabled: Final[bool] = True
    lowest: Final[int] = -7
    origin: Final[class_const__Point] = class_const__Point(0, 0)
    unit: Final[class_const__Point] = class_const__Point(1, 1)


def test_class_constant_value_type_read() -> None:
    assert class_const__Colors.gray.r == 0.5
    assert class_const__Colors.gray.g == 0.5
    assert class_const__Colors.gray.b == 0.5
    assert class_const__Colors.gray.a == 1.0
    assert class_const__Colors.white.r == 1.0
    assert class_const__Colors.black.r == 0.0
    assert class_const__Colors.red.r == 1.0
    assert class_const__Colors.red.g == 0.0


def test_class_constant_scalar_read() -> None:
    assert class_const__Limits.max_items == 1073741823
    assert class_const__Limits.epsilon == 0.5
    assert class_const__Limits.enabled
    assert class_const__Limits.lowest == -7


def test_class_constant_point_read() -> None:
    assert class_const__Limits.origin.x == 0
    assert class_const__Limits.origin.y == 0
    assert class_const__Limits.unit.x == 1
    assert class_const__Limits.unit.y == 1


def _channel_sum(c: class_const__Color) -> float:
    return c.r + c.g + c.b


def test_class_constant_passed_as_argument() -> None:
    # The constant is an ordinary value of its declared type: it passes to a
    # parameter, binds to a local, and compares structurally like any other
    # @value_type instance.
    assert _channel_sum(class_const__Colors.white) == 3.0
    assert _channel_sum(class_const__Colors.black) == 0.0
    bound: class_const__Color = class_const__Colors.gray
    assert bound == class_const__Color(0.5, 0.5, 0.5, 1.0)
    assert bound != class_const__Colors.white


def test_class_constant_read_from_a_method() -> None:
    # A read from inside another class's method resolves to the same
    # constant, with no receiver instance involved.
    class_const__Painter().check()


class class_const__Painter:
    def check(self) -> None:
        assert class_const__Colors.black.a == 1.0
        assert class_const__Limits.max_items == 1073741823


def test_final_field_without_initializer_is_still_a_field() -> None:
    # A `Final` field with NO class-body initializer stays ordinary
    # per-instance storage, assigned in `__init__` -- the class-constant
    # lowering requires an initializer and must not steal this shape.
    a: class_const__Tagged = class_const__Tagged(3)
    b: class_const__Tagged = class_const__Tagged(4)
    assert a.tag == 3
    assert b.tag == 4


class class_const__Tagged:
    tag: Final[int]

    def __init__(self, tag: int) -> None:
        self.tag = tag


@value_type
@dataclass(frozen=True)
class class_const__Line:
    a: class_const__Point
    b: class_const__Point


_class_const_calls: list[int] = []


def _class_const_compute(x: int) -> int:
    _class_const_calls.append(x)
    return x * 10


class class_const__Computed:
    plus: Final[int] = +5
    line: Final[class_const__Line] = class_const__Line(class_const__Point(1, 2), class_const__Point(-3, +4))
    computed: Final[int] = _class_const_compute(3)


def test_signed_nested_and_computed_values() -> None:
    assert class_const__Computed.plus == 5
    assert class_const__Computed.line.a.y == 2 and class_const__Computed.line.b == class_const__Point(-3, 4)
    assert class_const__Computed.computed == 30 and class_const__Computed().computed == 30
    assert _class_const_calls == [3]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_class_constant_value_type_read, test_class_constant_value_type_read.__name__)
    registry.add_test_method(test_class_constant_scalar_read, test_class_constant_scalar_read.__name__)
    registry.add_test_method(test_class_constant_point_read, test_class_constant_point_read.__name__)
    registry.add_test_method(test_class_constant_passed_as_argument, test_class_constant_passed_as_argument.__name__)
    registry.add_test_method(test_class_constant_read_from_a_method, test_class_constant_read_from_a_method.__name__)
    registry.add_test_method(
        test_final_field_without_initializer_is_still_a_field,
        test_final_field_without_initializer_is_still_a_field.__name__,
    )
    registry.add_test_method(test_signed_nested_and_computed_values, test_signed_nested_and_computed_values.__name__)
