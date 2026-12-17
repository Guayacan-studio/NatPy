# natpy-test: kind=case expect=run
# summary: a value-producing ternary (`None if ... else <value>`) whose result must fit a
#   std::optional<T>-shaped nullable *value* type (e.g. `int | None`, or an erased
#   IntEnum/StrEnum `| None`) -- the value-type analogue of ternary_nullable_return.py's
#   NullableRef<T> case. Formerly a gap in emit_ifexp: a bare `None` branch always rendered as
#   the literal `nullptr` (emit_constant's context-blind rendering), which std::optional<T> has
#   no converting constructor from, so `?:` failed to compile with no common operand type. Found
#   while fixing erased-IntEnum/StrEnum runtime construction (`SomeEnum(expr)`), whose real-world
#   motivating use (a real game's game_node2d.py `override_image_blend` getter) is exactly this
#   ternary shape.
from __future__ import annotations
from test_registry import ITestRegistry
from enum import IntEnum


def clamp_or_none(x: int) -> int | None:
    return None if x < 0 else x


def test_ternary_nullable_value_return_plain_int() -> None:
    assert clamp_or_none(-1) is None
    v = clamp_or_none(5)
    assert v is not None
    assert v == 5


class ternary_nullable_value_return__BlendMode(IntEnum):
    NONE = 0
    ADD = 1
    MOD = 2


NO_BLEND_OVERRIDE: int = -1


def blend_or_none(raw: int) -> ternary_nullable_value_return__BlendMode | None:
    return None if raw == NO_BLEND_OVERRIDE else ternary_nullable_value_return__BlendMode(raw)


def test_ternary_nullable_value_return_erased_enum() -> None:
    assert blend_or_none(NO_BLEND_OVERRIDE) is None
    b = blend_or_none(2)
    assert b is not None
    assert b == ternary_nullable_value_return__BlendMode.MOD


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ternary_nullable_value_return_plain_int,
                              test_ternary_nullable_value_return_plain_int.__name__)
    registry.add_test_method(test_ternary_nullable_value_return_erased_enum,
                              test_ternary_nullable_value_return_erased_enum.__name__)
