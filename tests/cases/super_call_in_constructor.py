# natpy-test: kind=case expect=run
# summary: `super().<method>(...)` (any method other than `__init__`) called from inside a
#   constructor body -- emit_constructor never set current_method_owner_class_ the way
#   emit_method does, so the `super().<method>(...)` codegen branch (which statically qualifies
#   the call against current_method_owner_class_->bases[0], since checker.cpp never resolves
#   `super()` to a ClassInterface at all) fell through and emitted the bare, undeclared
#   identifier `super` into the generated C++. Covers a call right after the leading
#   `super().__init__()` statement, a call with real arguments, and a call from a deeper (2+
#   level) subclass constructor.
# exercises: docs/04-compiler-internals/known-gaps.md #9 (`super().<method>(...)` doesn't compile
#   from inside a constructor body)
# note: deliberately does NOT follow the `super().<method>(...)` call with a `self.field = expr`
#   statement in the same constructor -- that combination hits a separate, pre-existing gap in
#   the field-init hoisting fold just below in this same function (touched_fields/unavailable_names
#   only track syntactic `self.attr` references in kept statements, not fields a called method
#   mutates internally), newly reachable now that this fix lets such a call compile at all. See
#   the follow-up task flagged for that; out of scope here.

from __future__ import annotations
from test_registry import ITestRegistry


class Base:
    total: int

    def __init__(self) -> None:
        self.total = 0

    def add_one(self, v: int) -> None:
        self.total += v

    def reset(self) -> None:
        self.total = 0


class Derived(Base):
    def __init__(self) -> None:
        super().__init__()
        super().add_one(5)


def test_super_call_right_after_super_init() -> None:
    d: Derived = Derived()
    assert d.total == 5


class DerivedTwice(Base):
    def __init__(self) -> None:
        super().__init__()
        super().add_one(1)
        super().add_one(2)
        super().reset()
        super().add_one(9)


def test_super_call_multiple_times_in_constructor() -> None:
    d: DerivedTwice = DerivedTwice()
    assert d.total == 9


class GrandDerived(Derived):
    def __init__(self) -> None:
        super().__init__()
        super().add_one(100)


def test_super_call_in_constructor_deeper_subclass() -> None:
    g: GrandDerived = GrandDerived()
    assert g.total == 105


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_super_call_right_after_super_init, test_super_call_right_after_super_init.__name__)
    registry.add_test_method(
        test_super_call_multiple_times_in_constructor, test_super_call_multiple_times_in_constructor.__name__
    )
    registry.add_test_method(
        test_super_call_in_constructor_deeper_subclass, test_super_call_in_constructor_deeper_subclass.__name__
    )
