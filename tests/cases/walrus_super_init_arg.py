# natpy-test: kind=case expect=run
# summary: a walrus (`:=`) target assigned inside a super().__init__() call
#   argument (nested inside a list-literal argument, mirroring
#   game/engine/controls/image.py's real `children=[Block(background=(img
#   := ImageBrush(...)))]` shape) is read again afterward as an ordinary local
#   in the rest of the constructor body.
# exercises: 03-semantics/control-flow.md (walrus/NamedExpr); classes-
#   inheritance.md (super().__init__() lowering)

from __future__ import annotations

from test_registry import ITestRegistry


class Leaf:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Base:
    children: list[Leaf]

    def __init__(self, children: list[Leaf]) -> None:
        self.children = children


class Derived(Base):
    _saved: Leaf

    def __init__(self, x: int) -> None:
        super().__init__(children=[(leaf := Leaf(x))])
        self._saved = leaf


def test_walrus_target_visible_after_super_init() -> None:
    d: Derived = Derived(42)
    assert d._saved.x == 42
    assert d.children[0].x == 42


def test_walrus_target_is_the_same_object_used_in_super_call() -> None:
    d: Derived = Derived(7)
    # The walrus binds one value, used both as the super().__init__()
    # argument and stored afterward -- not two separately-constructed Leaf
    # instances that merely compare equal.
    assert d._saved is d.children[0]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_walrus_target_visible_after_super_init,
                              test_walrus_target_visible_after_super_init.__name__)
    registry.add_test_method(test_walrus_target_is_the_same_object_used_in_super_call,
                              test_walrus_target_is_the_same_object_used_in_super_call.__name__)
