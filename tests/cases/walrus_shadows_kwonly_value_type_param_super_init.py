# natpy-test: kind=case expect=run
# summary: a super().__init__() argument walrus-reassigns a keyword-only parameter to ITSELF
#   (`color=(color := color or Color())`, a real game's real controls/numeric_up_down.py shape),
#   using a nullable `@value_type` dataclass' value-preserving `or` default. Two distinct bugs
#   this used to trip, both in emit_source.cpp:
#   1. `own_kwonly_arg_expr`/the "this constructor's own kwonly params" substitution block in
#      emit_constructor blindly re-installed the raw `__kw.color` present-bit ternary for every
#      kwonly parameter name, clobbering the walrus-prebound tuple-slot substitution
#      (walrus_prebound_names_) already installed for "color" -- so the super().__init__() call
#      itself, and this class's OWN later reads of "color", silently read the ORIGINAL
#      (possibly-still-null) parameter instead of the walrus-computed value.
#   2. Even once the right substitution won, reading the walrus target again afterward (`print`-
#      equivalent uses in the constructor body) re-applied narrow_read_expr's nullable-unwrap
#      (`.value()`) on top of a tuple slot that already holds the fully-narrowed, non-nullable
#      value -- a double-unwrap that doesn't even compile when the base's own field is
#      non-nullable, and would still be wrong even where it compiles.
# exercises: classes-inheritance.md (super().__init__() lowering, keyword-only parameters);
#   03-semantics/control-flow.md (walrus/NamedExpr, value-preserving `or`);
#   value-vs-reference.md (`@value_type` nullable storage)

from __future__ import annotations

from dataclasses import dataclass
from natpy import value_type

from test_registry import ITestRegistry


@value_type
@dataclass(frozen=True)
class Color:
    r: float = 0.0
    g: float = 0.0


class Base:
    color: Color | None

    def __init__(self, *, color: Color | None = None) -> None:
        self.color = color


class Widget(Base):
    last_seen_r: float
    last_seen_g: float

    def __init__(self, *, color: Color | None = None) -> None:
        super().__init__(
            color=(color := color or Color()),
        )
        # `color` here must read back the walrus-computed, always-non-null value -- not the
        # original (possibly-None) parameter.
        self.last_seen_r = color.r
        self.last_seen_g = color.g


def test_default_color_flows_through_walrus_and_base() -> None:
    w = Widget()
    assert w.last_seen_r == 0.0
    assert w.last_seen_g == 0.0
    assert w.color is not None
    assert w.color.r == 0.0
    assert w.color.g == 0.0


def test_explicit_color_flows_through_walrus_and_base() -> None:
    w = Widget(color=Color(9.0, 4.0))
    assert w.last_seen_r == 9.0
    assert w.last_seen_g == 4.0
    assert w.color is not None
    assert w.color.r == 9.0
    assert w.color.g == 4.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_default_color_flows_through_walrus_and_base,
                              test_default_color_flows_through_walrus_and_base.__name__)
    registry.add_test_method(test_explicit_color_flows_through_walrus_and_base,
                              test_explicit_color_flows_through_walrus_and_base.__name__)
