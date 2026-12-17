# natpy-test: kind=case expect=run
# summary: `isinstance()` narrowing on a bare `self` (not an attribute, not a different local)
#   followed by reading a `@property` declared on the narrowed-to subclass -- formerly
#   known-gaps.md #6. `self` never went through the ordinary local-variable scope
#   (`bind_resolved_params` skips the receiver; `type_of_name` special-cased it straight to
#   `self_type_stack_`), so isinstance() narrowing -- which only ever retypes a name by mutating
#   the ordinary `scopes_` local bindings -- had nowhere to record `self`'s narrowed type. Reading
#   a `@property` off that never-narrowed type then found no property on the base class and fell
#   back to plain (nonexistent) field-access codegen: a real C++ build error ("no member named
#   'extra' in 'Derived'") even though `Derived` genuinely declares that `@property`. An ordinary
#   narrowed local (not `self`) never hit this, since it already goes through `scopes_` --
#   confirmed here too (`describe_child`) as the working comparison case. Matches a real game's
#   documented `me: IGameNode = self` alias workaround (NATPY_MIGRATION.md).
from __future__ import annotations
from test_registry import ITestRegistry


class Base:
    def label(self) -> str:
        if isinstance(self, Derived):
            return "derived:" + str(self.extra)
        return "base"

    def describe_child(self, child: Base) -> str:
        # Comparison case: narrowing an ordinary (non-self) local already worked before this fix
        # -- reading a @property off it must keep working exactly the same way afterwards.
        if isinstance(child, Derived):
            return "child:" + str(child.extra)
        return "child:none"


class Derived(Base):
    @property
    def extra(self) -> int:
        return 42


class MoreDerived(Derived):
    @property
    def extra(self) -> int:
        return 99


def test_self_isinstance_property_narrowing_direct() -> None:
    assert Derived().label() == "derived:42"


def test_self_isinstance_property_narrowing_grandchild_override() -> None:
    assert MoreDerived().label() == "derived:99"


def test_self_isinstance_property_narrowing_no_match() -> None:
    assert Base().label() == "base"


def test_self_isinstance_property_narrowing_ordinary_local_comparison() -> None:
    base = Base()
    assert base.describe_child(Derived()) == "child:42"
    assert base.describe_child(base) == "child:none"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_isinstance_property_narrowing_direct,
                              test_self_isinstance_property_narrowing_direct.__name__)
    registry.add_test_method(test_self_isinstance_property_narrowing_grandchild_override,
                              test_self_isinstance_property_narrowing_grandchild_override.__name__)
    registry.add_test_method(test_self_isinstance_property_narrowing_no_match,
                              test_self_isinstance_property_narrowing_no_match.__name__)
    registry.add_test_method(test_self_isinstance_property_narrowing_ordinary_local_comparison,
                              test_self_isinstance_property_narrowing_ordinary_local_comparison.__name__)
