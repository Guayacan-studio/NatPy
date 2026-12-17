# natpy-test: kind=case expect=run
# summary: `super().<method>(...)` and `super().__init__(...)` binding their arguments against a
#   VARIADIC (`*args: T`) base signature -- plain positional packing, `*expr` star-forwarding, a
#   mix of fixed + variadic parameters, keyword-only parameters after `*args`, a reference-typed
#   element that needs a derived-to-base upcast, and a multi-level `super()` chain. A `super()`
#   call used to bypass call-site argument binding entirely (checker.cpp left it with no
#   CallBindingPlan, so codegen re-derived the arguments by hand and only built the `*args`
#   collection when the call site literally spelled `*expr`): `super().add(child)` and
#   `super().add(a, b, c, d)` handed each argument straight to the base's single `list[T]` C++
#   parameter ("no viable conversion from 'Ref<Node>' to 'Ref<list<Ref<Node>>>'", "too many
#   arguments to function call"), and `super().__init__(*sprites)` typed its Starred argument
#   context-free and emitted a literal `0` for the base constructor's collection argument.
# exercises: docs/03-semantics/functions-and-calls.md §3 (call-site argument binding, `super()`)
#   and §8 (variadic parameters, keyword-only bundle)

from __future__ import annotations
from test_registry import ITestRegistry


class Base:
    log: list[int]

    def __init__(self, *values: int) -> None:
        self.log = []
        for v in values:
            self.log.append(v)

    def add(self, *values: int) -> None:
        for v in values:
            self.log.append(v)

    def tagged(self, tag: int, *values: int) -> None:
        self.log.append(tag)
        for v in values:
            self.log.append(v)

    def scaled(self, *values: int, scale: int = 1) -> None:
        for v in values:
            self.log.append(v * scale)


class Derived(Base):
    def add(self, *values: int) -> None:
        # Forwards its own `*values` parameter straight through.
        super().add(*values)

    def add_one(self, v: int) -> None:
        super().add(v)

    def add_four(self, a: int, b: int, c: int, d: int) -> None:
        super().add(a, b, c, d)

    def add_mixed(self, seq: list[int]) -> None:
        super().add(1, *seq, 2)

    def add_nothing(self) -> None:
        super().add()

    def add_tagged(self) -> None:
        super().tagged(9, 1, 2)

    def add_tagged_bare(self) -> None:
        super().tagged(8)

    def add_tagged_spread(self, seq: list[int]) -> None:
        super().tagged(6, *seq)

    def add_scaled(self) -> None:
        super().scaled(1, 2, scale=10)

    def add_scaled_default(self) -> None:
        super().scaled(3, 4)


def test_super_vararg_single_positional() -> None:
    d: Derived = Derived()
    d.add_one(1)
    assert d.log == [1]


def test_super_vararg_several_positional() -> None:
    d: Derived = Derived()
    d.add_four(2, 3, 4, 5)
    assert d.log == [2, 3, 4, 5]


def test_super_vararg_spread_forward() -> None:
    d: Derived = Derived()
    d.add(7, 8)
    assert d.log == [7, 8]


def test_super_vararg_mixed_literal_and_spread() -> None:
    seq: list[int] = [7, 8]
    d: Derived = Derived()
    d.add_mixed(seq)
    assert d.log == [1, 7, 8, 2]


def test_super_vararg_no_arguments() -> None:
    d: Derived = Derived()
    d.add_nothing()
    assert len(d.log) == 0


def test_super_fixed_then_vararg() -> None:
    d: Derived = Derived()
    d.add_tagged()
    assert d.log == [9, 1, 2]


def test_super_fixed_then_empty_vararg() -> None:
    d: Derived = Derived()
    d.add_tagged_bare()
    assert d.log == [8]


def test_super_fixed_then_spread_vararg() -> None:
    seq: list[int] = [4, 5]
    d: Derived = Derived()
    d.add_tagged_spread(seq)
    assert d.log == [6, 4, 5]


def test_super_vararg_with_keyword_only() -> None:
    d: Derived = Derived()
    d.add_scaled()
    assert d.log == [10, 20]


def test_super_vararg_keyword_only_default() -> None:
    d: Derived = Derived()
    d.add_scaled_default()
    assert d.log == [3, 4]


# ---------------------------------------------------------------------------
# Reference-typed elements: the base collects `*items: Item`, the call site
# passes a `SubItem`, so each packed element needs the same derived-to-base
# upcast an ordinary call's argument gets.
# ---------------------------------------------------------------------------


class Item:
    weight: int

    def __init__(self, weight: int) -> None:
        self.weight = weight


class SubItem(Item):
    def __init__(self, weight: int) -> None:
        super().__init__(weight * 2)


class Bag:
    items: list[Item]

    def __init__(self) -> None:
        self.items = []

    def put(self, *entries: Item) -> None:
        for e in entries:
            self.items.append(e)


class LoggingBag(Bag):
    def put_one(self, entry: SubItem) -> None:
        super().put(entry)

    def put_two(self, a: Item, b: SubItem) -> None:
        super().put(a, b)


def test_super_vararg_reference_elements_upcast() -> None:
    b: LoggingBag = LoggingBag()
    b.put_one(SubItem(3))
    assert len(b.items) == 1
    assert b.items[0].weight == 6

    b.put_two(Item(1), SubItem(5))
    assert len(b.items) == 3
    assert b.items[1].weight == 1
    assert b.items[2].weight == 10


# ---------------------------------------------------------------------------
# `super().__init__(...)` into a variadic base constructor -- lowered into the
# C++ member-initializer list, not an ordinary call, so it needs the same
# packing built separately there.
# ---------------------------------------------------------------------------


class Ctor(Base):
    tag: int

    def __init__(self, tag: int, *values: int) -> None:
        super().__init__(*values)
        self.tag = tag


class CtorPositional(Base):
    tag: int

    def __init__(self, tag: int, a: int, b: int) -> None:
        super().__init__(a, b)
        self.tag = tag


class CtorGrand(Ctor):
    label: int

    def __init__(self, label: int, *values: int) -> None:
        super().__init__(100, *values)
        self.label = label


def test_super_init_vararg_spread_forward() -> None:
    c: Ctor = Ctor(5, 1, 2)
    assert c.tag == 5
    assert c.log == [1, 2]


def test_super_init_vararg_empty_spread() -> None:
    c: Ctor = Ctor(6)
    assert c.tag == 6
    assert len(c.log) == 0


def test_super_init_vararg_positional_pack() -> None:
    c: CtorPositional = CtorPositional(1, 2, 3)
    assert c.tag == 1
    assert c.log == [2, 3]


def test_super_init_vararg_three_level_chain() -> None:
    c: CtorGrand = CtorGrand(11, 1, 2)
    assert c.label == 11
    assert c.tag == 100
    assert c.log == [1, 2]


# ---------------------------------------------------------------------------
# A base constructor mixing a fixed parameter, `*args`, and a keyword-only
# parameter after it: every fixed slot ahead of the collection has to be
# spelled in the C++ initializer once the collection itself is.
# ---------------------------------------------------------------------------


class FixedVarBase:
    log: list[int]

    def __init__(self, first: int, *rest: int, extra: int = 7) -> None:
        self.log = []
        self.log.append(first)
        for v in rest:
            self.log.append(v)
        self.log.append(extra)


class FixedVarKeyword(FixedVarBase):
    def __init__(self) -> None:
        super().__init__(1, 2, 3, extra=9)


class FixedVarDefaultKeyword(FixedVarBase):
    def __init__(self) -> None:
        super().__init__(4, 5)


def test_super_init_fixed_vararg_keyword_only() -> None:
    f: FixedVarKeyword = FixedVarKeyword()
    assert f.log == [1, 2, 3, 9]


def test_super_init_fixed_vararg_keyword_only_default() -> None:
    f: FixedVarDefaultKeyword = FixedVarDefaultKeyword()
    assert f.log == [4, 5, 7]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_super_vararg_single_positional, test_super_vararg_single_positional.__name__)
    registry.add_test_method(test_super_vararg_several_positional, test_super_vararg_several_positional.__name__)
    registry.add_test_method(test_super_vararg_spread_forward, test_super_vararg_spread_forward.__name__)
    registry.add_test_method(
        test_super_vararg_mixed_literal_and_spread, test_super_vararg_mixed_literal_and_spread.__name__
    )
    registry.add_test_method(test_super_vararg_no_arguments, test_super_vararg_no_arguments.__name__)
    registry.add_test_method(test_super_fixed_then_vararg, test_super_fixed_then_vararg.__name__)
    registry.add_test_method(test_super_fixed_then_empty_vararg, test_super_fixed_then_empty_vararg.__name__)
    registry.add_test_method(test_super_fixed_then_spread_vararg, test_super_fixed_then_spread_vararg.__name__)
    registry.add_test_method(test_super_vararg_with_keyword_only, test_super_vararg_with_keyword_only.__name__)
    registry.add_test_method(test_super_vararg_keyword_only_default, test_super_vararg_keyword_only_default.__name__)
    registry.add_test_method(
        test_super_vararg_reference_elements_upcast, test_super_vararg_reference_elements_upcast.__name__
    )
    registry.add_test_method(test_super_init_vararg_spread_forward, test_super_init_vararg_spread_forward.__name__)
    registry.add_test_method(test_super_init_vararg_empty_spread, test_super_init_vararg_empty_spread.__name__)
    registry.add_test_method(test_super_init_vararg_positional_pack, test_super_init_vararg_positional_pack.__name__)
    registry.add_test_method(
        test_super_init_vararg_three_level_chain, test_super_init_vararg_three_level_chain.__name__
    )
    registry.add_test_method(
        test_super_init_fixed_vararg_keyword_only, test_super_init_fixed_vararg_keyword_only.__name__
    )
    registry.add_test_method(
        test_super_init_fixed_vararg_keyword_only_default,
        test_super_init_fixed_vararg_keyword_only_default.__name__,
    )
