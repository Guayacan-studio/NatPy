# natpy-test: kind=case expect=run
# summary: a keyword-only parameter's `is not None`/`is None` narrowing test, read from
#   inside a walrus target's own construction expression, itself nested inside a
#   super().__init__() argument -- matches a real game's button.py real shape:
#   `super().__init__(padding=padding, children=[outline := Panel(margin=Box(-padding.left if
#   padding is not None else -3, ...), children=[selector_img := Image(...)])])`. Distinct
#   from kwonly_nested_super_init_arg.py (a bare kwonly-param *read*, no narrowing test) and
#   from nested_walrus_in_walrus.py (nested walrus targets, no outer-scope kwonly-param
#   narrowing test): the combination of both -- an `is not None` check on an outer
#   constructor's own keyword-only parameter, evaluated inside a nested walrus'd call
#   argument -- used to emit a bare, undeclared `padding` identifier for the narrowing
#   *condition* itself (`padding.has_value()`), even though the narrowed *value* access
#   correctly substituted `__kw.padding`. See emit_source.cpp's emit_compare_pair Is/IsNot
#   special case and Scope::relocated.
# exercises: classes-inheritance.md (super().__init__() lowering, keyword-only parameters);
#   03-semantics/control-flow.md (walrus/NamedExpr); nullability.md (`is not None` narrowing)

from __future__ import annotations

from test_registry import ITestRegistry


class Box:
    left: int
    top: int

    def __init__(self, left: int, top: int) -> None:
        self.left = left
        self.top = top


class Image:
    tag: str

    def __init__(self, tag: str) -> None:
        self.tag = tag


class Panel:
    margin: Box
    children: list[Image]

    def __init__(self, margin: Box, children: list[Image]) -> None:
        self.margin = margin
        self.children = children


class Block:
    outline: Panel
    selector_img: Image

    def __init__(self, outline: Panel, selector_img: Image) -> None:
        self.outline = outline
        self.selector_img = selector_img


# Mirrors button.py: `padding` is this constructor's own keyword-only parameter, read via an
# `is not None` narrowing test from inside `outline`'s own walrus'd construction expression,
# which is itself nested inside another walrus target (`selector_img`) one level deeper.
class Button(Block):
    def __init__(self, *, padding: Box | None = None) -> None:
        super().__init__(
            outline := Panel(
                margin=Box(
                    -padding.left if padding is not None else -3,
                    -padding.top if padding is not None else -3,
                ),
                children=[selector_img := Image("cursor")],
            ),
            outline.children[0],
        )
        assert selector_img is outline.children[0]


def test_kwonly_narrowed_in_nested_walrus_default() -> None:
    b = Button()
    assert b.outline.margin.left == -3
    assert b.outline.margin.top == -3
    assert b.selector_img.tag == "cursor"
    assert b.selector_img is b.outline.children[0]


def test_kwonly_narrowed_in_nested_walrus_explicit() -> None:
    b = Button(padding=Box(5, 7))
    assert b.outline.margin.left == -5
    assert b.outline.margin.top == -7
    assert b.selector_img.tag == "cursor"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_kwonly_narrowed_in_nested_walrus_default, test_kwonly_narrowed_in_nested_walrus_default.__name__
    )
    registry.add_test_method(
        test_kwonly_narrowed_in_nested_walrus_explicit, test_kwonly_narrowed_in_nested_walrus_explicit.__name__
    )
