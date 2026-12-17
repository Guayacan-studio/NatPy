# natpy-test: kind=case expect=run
# summary: a keyword-only parameter referenced several calls deep inside a
#   super().__init__() argument's own expression tree (not that argument's own
#   top-level value) still resolves correctly in the member-initializer list.
# exercises: classes-inheritance.md (super().__init__() lowering, keyword-only
#   parameters)

from __future__ import annotations

from test_registry import ITestRegistry


class Leaf:
    tag: str

    def __init__(self, tag: str | None) -> None:
        self.tag = tag if tag is not None else "default"


class Wrapper:
    inner: Leaf

    def __init__(self, inner: Leaf) -> None:
        self.inner = inner


class Base:
    children: list[Wrapper]

    def __init__(self, children: list[Wrapper]) -> None:
        self.children = children


# `Derived.__init__` is entirely keyword-only, and its `tag` parameter is read
# two calls deep inside the super().__init__() argument tree
# (`children=[Wrapper(Leaf(tag))]`), not as that argument's own top-level
# value the way `own_kwonly_arg_expr`'s bare-Name special case alone would
# cover -- mirrors game/engine/controls/panels/button.py's real
# `children=[..., Panel(..., children=[Image(cursor, ...)])]` shape, where
# `cursor` sits inside a nested Panel's own nested Image call. Before this
# fix this compiled to a bare, undeclared `tag` identifier at member-
# initializer-list time (no shadow local exists there yet -- that only
# happens once the constructor body's own unpack prologue runs). Some
# toolchains silently let a single occurrence of this slide (matching
# Clang's own behavior of only reporting a repeated identical undeclared
# identifier once), which is exactly what let button.py's own broken
# shape ship unnoticed until a *second*, textually-separate use of the same
# rendered argument text (its `Button::__vbase_arg_children` deep-virtual-
# base-forwarding helper, a real, reproducible "use of undeclared identifier
# 'cursor'" there) exposed it as a genuine, not merely leniently-tolerated,
# compiler bug.
class Derived(Base):
    def __init__(self, *, tag: str | None = None) -> None:
        super().__init__(children=[Wrapper(Leaf(tag))])


def test_kwonly_nested_super_init_arg_default() -> None:
    d = Derived()
    assert d.children[0].inner.tag == "default"


def test_kwonly_nested_super_init_arg_explicit() -> None:
    d = Derived(tag="custom")
    assert d.children[0].inner.tag == "custom"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_kwonly_nested_super_init_arg_default, test_kwonly_nested_super_init_arg_default.__name__
    )
    registry.add_test_method(
        test_kwonly_nested_super_init_arg_explicit, test_kwonly_nested_super_init_arg_explicit.__name__
    )
