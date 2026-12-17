# natpy-test: kind=case expect=run
# summary: a walrus (`:=`) target assigned inside a call argument, where that call is itself
#   nested inside the argument of ANOTHER walrus-assigning call, both inside a
#   super().__init__() argument -- matches a real game's button.py
#   `super().__init__(..., children=[outline := Panel(..., children=[selector_img :=
#   Image(...)])])`. Each walrus target is read again afterward as an ordinary local in the
#   rest of the constructor body, and must be the SAME object used inside the outer target's
#   own tree, not a second, separately-constructed one. Also exercises a 3-level chain, since
#   the fix generalizes to arbitrary nesting depth rather than special-casing exactly 2.
# exercises: 03-semantics/control-flow.md (walrus/NamedExpr); classes-
#   inheritance.md (super().__init__() lowering)

from __future__ import annotations

from test_registry import ITestRegistry


class Block:
    children: list[object]

    def __init__(self, children: list[object]) -> None:
        self.children = children


class Image(Block):
    tag: str

    def __init__(self, tag: str) -> None:
        super().__init__(children=[])
        self.tag = tag


class Panel(Block):
    label: str

    def __init__(self, label: str, children: list[object]) -> None:
        super().__init__(children=children)
        self.label = label


class Button(Block):
    outline: Panel
    selector_img: Image

    def __init__(self) -> None:
        super().__init__(children=[outline := Panel("frame", children=[selector_img := Image("cursor")])])
        self.outline = outline
        self.selector_img = selector_img


class Wrapper(Block):
    inner: Panel
    outline: Panel
    selector_img: Image

    def __init__(self) -> None:
        # A 3-level chain: `inner` wraps `outline` wraps `selector_img`, all three walrus
        # targets nested inside one another inside a single super().__init__() argument.
        super().__init__(
            children=[
                inner := Panel(
                    "outer",
                    children=[outline := Panel("frame", children=[selector_img := Image("cursor")])],
                )
            ]
        )
        self.inner = inner
        self.outline = outline
        self.selector_img = selector_img


def test_two_level_nested_walrus_values() -> None:
    b: Button = Button()
    assert b.selector_img.tag == "cursor"
    assert b.outline.label == "frame"
    assert len(b.outline.children) == 1


def test_two_level_nested_walrus_identity() -> None:
    b: Button = Button()
    # The inner walrus binds one value, used both inside the outer walrus's own construction
    # and stored afterward -- not two separately-constructed Image instances that merely
    # compare equal.
    assert b.outline.children[0] is b.selector_img
    # Same for the outer walrus against the top-level super().__init__() argument.
    assert b.children[0] is b.outline


def test_three_level_nested_walrus_values() -> None:
    w: Wrapper = Wrapper()
    assert w.selector_img.tag == "cursor"
    assert w.outline.label == "frame"
    assert w.inner.label == "outer"


def test_three_level_nested_walrus_identity() -> None:
    w: Wrapper = Wrapper()
    assert w.inner.children[0] is w.outline
    assert w.outline.children[0] is w.selector_img
    assert w.children[0] is w.inner


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_two_level_nested_walrus_values, test_two_level_nested_walrus_values.__name__)
    registry.add_test_method(test_two_level_nested_walrus_identity, test_two_level_nested_walrus_identity.__name__)
    registry.add_test_method(test_three_level_nested_walrus_values, test_three_level_nested_walrus_values.__name__)
    registry.add_test_method(test_three_level_nested_walrus_identity, test_three_level_nested_walrus_identity.__name__)
