# natpy-test: kind=case expect=run
# summary: `self.field = <bare kwonly param> or <fallback call>` hoists into the member-init
#   list even though the field has no default constructor, once __init__ has keyword-only params
# exercises: classes-inheritance.md, functions-and-calls.md

from __future__ import annotations
from test_registry import ITestRegistry


# A plain reference type with no default constructor -- mirrors
# game/engine/sdl3/sdl3_font.py's SDL3Font (a cpp-glue class with only a
# raw-emitted constructor), but reproduces with an ordinary class too.
class Font:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def default_font() -> Font:
    return Font("default")


# `Widget.__init__` is entirely keyword-only -- mirroring
# game/engine/controls/text_block.py's `TextBlock.__init__` -- and its
# `font` field is assigned via the common "value or a computed default"
# idiom (`self.__font = font or sys_sdl3_font(...)`). Before this fix, ANY
# keyword-only parameter on the constructor made this hoist fall through to
# "kept as a body statement", leaving `font` field to reach the constructor
# body via an implicit (deleted) default-construct -- a hard compile error
# for a no-default-ctor field like this one.
class Widget:
    font: Font
    label: str

    def __init__(
        self,
        *,
        font: Font | None = None,
        label: str = "",
    ) -> None:
        self.font = font or default_font()
        self.label = label


def test_kwonly_or_default_field_hoist_uses_default() -> None:
    w = Widget()
    assert w.font.name == "default"
    assert w.label == ""


def test_kwonly_or_default_field_hoist_uses_explicit() -> None:
    w = Widget(font=Font("custom"), label="hi")
    assert w.font.name == "custom"
    assert w.label == "hi"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_kwonly_or_default_field_hoist_uses_default, test_kwonly_or_default_field_hoist_uses_default.__name__
    )
    registry.add_test_method(
        test_kwonly_or_default_field_hoist_uses_explicit, test_kwonly_or_default_field_hoist_uses_explicit.__name__
    )
