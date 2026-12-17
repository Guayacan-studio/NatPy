# natpy-test: kind=case expect=run
# summary: a keyword-only int param defaulting to a module-level Final[int] constant compiles;
#   the "was this kwarg passed? use it : use the default" ternary must emit the real default
#   expression, not a bare `{}` initializer list, in its false branch
# exercises: functions-and-calls.md, classes-inheritance.md

from __future__ import annotations
from typing import Final
from test_registry import ITestRegistry

# mirrors game/engine/limits.py's INT_H_MAX exactly, `**` included: is_constexpr_literal_
# initializer/render_constexpr_initializer (type_mapping.cpp) had no Pow case, so this specific
# initializer shape was never constexpr-eligible and render_final_name_default silently fell
# through to the `{}` default -- fine everywhere else `{}` is a valid initializer, but not as
# a ternary operand (kwonly_present_expr/emit_kwonly_unpack_prologue, emit_source.cpp), which
# is exactly what turns a keyword-only parameter's default into a hard compile error.
_INT_H_MAX: Final[int] = 2**30 - 1


# mirrors game/engine/controls/framework_element.py's FrameworkElement.__init__: several
# keyword-only int params all defaulting to the same Final[int] constant, which is what makes
# the generated per-kwarg dispatch ternary need to re-emit that default expression more than
# once.
class Widget:
    max_width: int
    max_height: int
    tab_index: int

    def __init__(
        self,
        *,
        max_width: int = _INT_H_MAX,
        max_height: int = _INT_H_MAX,
        tab_index: int = _INT_H_MAX,
    ) -> None:
        self.max_width = max_width
        self.max_height = max_height
        self.tab_index = tab_index


def test_kwonly_scalar_final_default_ternary_uses_defaults() -> None:
    w = Widget()
    assert w.max_width == _INT_H_MAX
    assert w.max_height == _INT_H_MAX
    assert w.tab_index == _INT_H_MAX


def test_kwonly_scalar_final_default_ternary_uses_explicit() -> None:
    w = Widget(max_width=5, tab_index=7)
    assert w.max_width == 5
    assert w.max_height == _INT_H_MAX
    assert w.tab_index == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_kwonly_scalar_final_default_ternary_uses_defaults,
        test_kwonly_scalar_final_default_ternary_uses_defaults.__name__,
    )
    registry.add_test_method(
        test_kwonly_scalar_final_default_ternary_uses_explicit,
        test_kwonly_scalar_final_default_ternary_uses_explicit.__name__,
    )
