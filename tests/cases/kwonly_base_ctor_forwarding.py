# natpy-test: kind=case expect=run
# summary: a subclass whose own __init__ is keyword-only forwards its bare keyword-only params, by name, to a base whose __init__ is entirely keyword-only
# exercises: functions-and-calls.md, classes-inheritance.md

from __future__ import annotations
from test_registry import ITestRegistry


# `Base.__init__` is entirely keyword-only, mirroring
# game/engine/controls/ui_element.py's `UIElement.__init__` shape.
class Base:
    visibility: int
    tab_index: int
    label: str

    def __init__(self, *, visibility: int = 1, tab_index: int = 100, label: str = "base") -> None:
        self.visibility = visibility
        self.tab_index = tab_index
        self.label = label


# `Derived.__init__` forwards two of its own keyword-only params, by bare
# name, to `Base`'s keyword-only params -- mirroring
# game/engine/controls/framework_element.py's
# `super().__init__(visibility=visibility, tab_index=tab_index, ...)` call
# to `UIElement`. `label` is deliberately never forwarded, so `Base` must
# fall back to its own declared default for it.
class Derived(Base):
    extra: int

    def __init__(self, *, extra: int = 0, visibility: int = 2, tab_index: int = 200) -> None:
        super().__init__(visibility=visibility, tab_index=tab_index)
        self.extra = extra


def test_kwonly_base_ctor_forwarding_defaults() -> None:
    d = Derived()
    assert d.visibility == 2
    assert d.tab_index == 200
    assert d.label == "base"
    assert d.extra == 0


def test_kwonly_base_ctor_forwarding_explicit() -> None:
    d = Derived(extra=5, visibility=9, tab_index=42)
    assert d.visibility == 9
    assert d.tab_index == 42
    assert d.label == "base"
    assert d.extra == 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_kwonly_base_ctor_forwarding_defaults, test_kwonly_base_ctor_forwarding_defaults.__name__
    )
    registry.add_test_method(
        test_kwonly_base_ctor_forwarding_explicit, test_kwonly_base_ctor_forwarding_explicit.__name__
    )
