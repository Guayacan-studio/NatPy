# natpy-test: kind=case expect=run
# summary: a varargs `__init__(self, *values: T) -> None` on a base class must default to an
#   empty collection in the generated C++ constructor, so a subclass's bare `super().__init__()`
#   (zero arguments) compiles. Before this fix, the synthesized `*values` C++ constructor
#   parameter had no default at all (only `**kwargs` got one) -- `SuperInitCallShape::is_bare`'s
#   codegen ("cur calls super().__init__() with zero arguments: base_ci is left entirely at its
#   own defaults") then either emitted an explicit `Base()` initializer or fell back to implicit
#   C++ base default-construction, and either way the base's real constructor required exactly
#   one argument, so the derived class failed to compile with
#   "candidate constructor not viable: requires single argument 'values', but no arguments were
#   provided" -- reproduced first against a real game build (Group2D/GridGroup).
# exercises: docs/03-semantics/functions-and-calls.md §8 (variadic parameters); the varargs
#   default-argument fix in emit_header.cpp's render_params (VarArg branch, mirroring the
#   pre-existing KwArg branch just above it).

from __future__ import annotations
from test_registry import ITestRegistry


class Group:
    count: int

    def __init__(self, *values: int) -> None:
        total: int = 0
        for v in values:
            total += v
        self.count = total


class EmptyGroup(Group):
    label: str

    def __init__(self, label: str) -> None:
        # Bare `super().__init__()` -- zero arguments -- relies on the base's `*values`
        # parameter defaulting to an empty collection in the generated C++ constructor.
        super().__init__()
        self.label = label


class GrandEmptyGroup(EmptyGroup):
    tag: str

    def __init__(self, label: str, tag: str) -> None:
        # A second, independent bare `super().__init__()` one level further up the chain
        # (EmptyGroup's own __init__, which itself bare-calls into the vararg base).
        super().__init__(label)
        self.tag = tag


def test_bare_super_init_with_vararg_base_defaults_to_empty() -> None:
    g: EmptyGroup = EmptyGroup("empty")
    assert g.count == 0
    assert g.label == "empty"


def test_bare_super_init_two_levels_deep() -> None:
    g: GrandEmptyGroup = GrandEmptyGroup("empty", "root")
    assert g.count == 0
    assert g.label == "empty"
    assert g.tag == "root"


def test_direct_vararg_base_construction_with_and_without_args() -> None:
    # The normal (non-inheritance) case must keep working exactly as before: explicit
    # arguments, and an explicit-but-empty call, both already went through
    # CallBindingPlan/render_vararg_collection unconditionally (never relying on a C++
    # default) -- this fix must not disturb that.
    filled: Group = Group(1, 2, 3)
    assert filled.count == 6
    empty: Group = Group()
    assert empty.count == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_bare_super_init_with_vararg_base_defaults_to_empty,
        test_bare_super_init_with_vararg_base_defaults_to_empty.__name__,
    )
    registry.add_test_method(
        test_bare_super_init_two_levels_deep,
        test_bare_super_init_two_levels_deep.__name__,
    )
    registry.add_test_method(
        test_direct_vararg_base_construction_with_and_without_args,
        test_direct_vararg_base_construction_with_and_without_args.__name__,
    )
