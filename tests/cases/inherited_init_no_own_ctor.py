# natpy-test: kind=case expect=run
# summary: a class with no `__init__` of its own inherits its nearest ancestor's
#   constructor unchanged, Python-inheritance-style -- NatPy must synthesize a real
#   delegating C++ constructor (same signature, same defaults) rather than requiring
#   every class to hand-write a trivial `def __init__(self, ...): super().__init__(...)`
#   passthrough. Covers a direct 2-level chain and a 3-level chain with an intermediate
#   no-`__init__` class, both with a real (non-default-constructible) virtual base.
# exercises: 01-type-system/classes-inheritance.md

from __future__ import annotations
from test_registry import ITestRegistry


class Base:
    _a: int
    _b: int

    def __init__(self, a: int, b: int) -> None:
        self._a = a
        self._b = b

    def total(self) -> int:
        return self._a + self._b


class Derived(Base):
    # No own __init__ at all -- inherits Base's exact (a, b) signature.
    def bonus(self) -> int:
        return self.total() * 2


class Mid(Derived):
    # No own __init__ either -- inherits (transitively, through Derived) Base's signature.
    pass


class Leaf(Mid):
    # A third consecutive no-__init__ hop -- still inherits Base's exact signature.
    def label(self) -> str:
        return f"leaf:{self.total()}"


def test_direct_two_level_inherited_ctor() -> None:
    d = Derived(3, 4)
    assert d.total() == 7
    assert d.bonus() == 14


def test_deep_chain_inherited_ctor_through_multiple_no_init_hops() -> None:
    leaf = Leaf(10, 5)
    assert leaf.total() == 15
    assert leaf.label() == "leaf:15"
    mid = Mid(1, 2)
    assert mid.total() == 3


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_direct_two_level_inherited_ctor, test_direct_two_level_inherited_ctor.__name__)
    registry.add_test_method(
        test_deep_chain_inherited_ctor_through_multiple_no_init_hops,
        test_deep_chain_inherited_ctor_through_multiple_no_init_hops.__name__,
    )
