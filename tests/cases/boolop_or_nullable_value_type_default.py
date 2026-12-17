# natpy-test: kind=case expect=run
# summary: `x or Default()` where `x` is a nullable `@value_type`/`@dataclass` with no
#   `__bool__`/`__len__` of its own must be value-preserving, exactly like real Python: `bool(x)`
#   for such a type is `x is not None`, so `padding or Box()` is `padding if padding is not None
#   else Box()` -- not always `Box()` (a synthetic-`bool`-typed `or`/`and` never even seeing the
#   real operand values would produce that). Covers both the `@value_type` (by-value,
#   `std::optional<T>`-backed when nullable) and plain-`@dataclass` (`Ref<T>`/`NullableRef<T>`-
#   backed) storage shapes, plus `and`, plus a chained 3-operand `or`.
# exercises: value-vs-reference.md; operators-dunders.md §3a (natpy_truthy dispatch)

from __future__ import annotations

from dataclasses import dataclass
from natpy import value_type

from test_registry import ITestRegistry


@value_type
@dataclass
class Box:
    w: int
    h: int


@dataclass
class Padding:
    left: int
    right: int


def with_default_box(padding: Box | None = None) -> Box:
    return padding or Box(1, 1)


def with_default_padding(padding: Padding | None = None) -> Padding:
    return padding or Padding(2, 2)


def with_fallback_when_falsy(padding: Padding | None) -> Padding | None:
    # `and`: returns the first falsy operand (`padding` when `None`), else the last.
    return padding and Padding(9, 9)


def chained_or(a: Box | None, b: Box | None, c: Box) -> Box:
    return a or b or c


def test_value_type_or_none_uses_default() -> None:
    b: Box = with_default_box(None)
    assert b.w == 1 and b.h == 1


def test_value_type_or_real_value_keeps_it() -> None:
    b: Box = with_default_box(Box(5, 6))
    assert b.w == 5 and b.h == 6


def test_reference_type_or_none_uses_default() -> None:
    p: Padding = with_default_padding(None)
    assert p.left == 2 and p.right == 2


def test_reference_type_or_real_value_keeps_it() -> None:
    p: Padding = with_default_padding(Padding(7, 8))
    assert p.left == 7 and p.right == 8


def test_and_with_none_short_circuits_to_none_like_value() -> None:
    # padding is None -> `and` returns it (None) unconditionally -- both branches must agree.
    result: Padding | None = with_fallback_when_falsy(None)
    assert result is None


def test_and_with_real_value_returns_right_operand() -> None:
    result: Padding | None = with_fallback_when_falsy(Padding(3, 4))
    assert result is not None
    assert result.left == 9 and result.right == 9


def test_chained_or_picks_first_non_none() -> None:
    fallback: Box = Box(0, 0)
    r1: Box = chained_or(None, Box(2, 2), fallback)
    assert r1.w == 2 and r1.h == 2
    r2: Box = chained_or(Box(3, 3), None, fallback)
    assert r2.w == 3 and r2.h == 3
    r3: Box = chained_or(None, None, fallback)
    assert r3.w == 0 and r3.h == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_value_type_or_none_uses_default, test_value_type_or_none_uses_default.__name__)
    registry.add_test_method(test_value_type_or_real_value_keeps_it, test_value_type_or_real_value_keeps_it.__name__)
    registry.add_test_method(test_reference_type_or_none_uses_default,
                              test_reference_type_or_none_uses_default.__name__)
    registry.add_test_method(test_reference_type_or_real_value_keeps_it,
                              test_reference_type_or_real_value_keeps_it.__name__)
    registry.add_test_method(test_and_with_none_short_circuits_to_none_like_value,
                              test_and_with_none_short_circuits_to_none_like_value.__name__)
    registry.add_test_method(test_and_with_real_value_returns_right_operand,
                              test_and_with_real_value_returns_right_operand.__name__)
    registry.add_test_method(test_chained_or_picks_first_non_none, test_chained_or_picks_first_non_none.__name__)
