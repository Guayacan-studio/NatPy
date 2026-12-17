# natpy-test: kind=case expect=run
# summary: `self.field = SomeType(self, <kwonly param>)` (a call, not a bare kwonly name)
#   still hoists into the member-init list once __init__ has keyword-only params, even though
#   the field has no default constructor
# exercises: classes-inheritance.md, functions-and-calls.md

from __future__ import annotations
from typing import Optional
from test_registry import ITestRegistry


# A plain reference type with no default constructor -- mirrors
# game/engine/controls/panels/panel.py's `ElementCollection`, constructed from
# `self` and an optional keyword-only-sourced generator.
class Bucket:
    owner_label: str
    seed: int

    def __init__(self, owner: Owner, seed: Optional[int]) -> None:
        self.owner_label = owner.label
        self.seed = seed if seed is not None else -1


# `Owner.__init__` is entirely keyword-only, and its `items` field is assigned via
# `Bucket(self, seed)` -- a call expression that reads the keyword-only `seed`
# parameter as one of several arguments, not as the RHS's whole bare value (that
# narrower shape was already covered by `kwonly_or_default_field_hoist.py`). Before this
# fix, any RHS shape other than a bare keyword-only name (or `name or fallback`) made the
# hoist fall through to "kept as a body statement", leaving a no-default-ctor field like
# `items` to reach the constructor body via an implicit (deleted) default-construct -- a
# hard compile error identical to a real game's `panel.cpp:154: call to deleted constructor
# of 'NatPy::rt::Ref<ElementCollection>'`.
class Owner:
    label: str
    items: Bucket

    def __init__(
        self,
        *,
        label: str = "owner",
        seed: Optional[int] = None,
    ) -> None:
        self.label = label
        self.items = Bucket(self, seed)


def test_kwonly_call_arg_field_hoist_default_seed() -> None:
    o = Owner()
    assert o.items.owner_label == "owner"
    assert o.items.seed == -1


def test_kwonly_call_arg_field_hoist_explicit_seed() -> None:
    o = Owner(label="custom", seed=7)
    assert o.items.owner_label == "custom"
    assert o.items.seed == 7


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_kwonly_call_arg_field_hoist_default_seed, test_kwonly_call_arg_field_hoist_default_seed.__name__
    )
    registry.add_test_method(
        test_kwonly_call_arg_field_hoist_explicit_seed, test_kwonly_call_arg_field_hoist_explicit_seed.__name__
    )
