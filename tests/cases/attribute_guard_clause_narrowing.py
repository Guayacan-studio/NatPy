# natpy-test: kind=case expect=run
# summary: a `self.__attr is None: return`-shaped guard clause (nullability.md §4) must narrow
#   every later read of that same attribute chain, including a read inside a NESTED `if` whose
#   own condition is unrelated (checks a different attribute entirely) -- checker.cpp's
#   compute_narrowing_if_false previously had NO attribute-chain support at all (only a bare
#   Name), so a guard clause on `self.__attr`/`self._attr` never propagated any narrowing past
#   itself, unlike the already-working `if self.__attr is not None: ...` then-branch case
#   (attribute_narrowing.py). Reproduces a real game's game_node2d.py::_resolve_texture regression.
# exercises: nullability.md
from __future__ import annotations
from test_registry import ITestRegistry


class Holder:
    tag: int

    def __init__(self, tag: int) -> None:
        self.tag = tag


def consume(h: Holder) -> int:
    return h.tag


class MangledGuard:
    __image: Holder | None
    __other: bool

    def __init__(self, image: Holder | None, other: bool) -> None:
        self.__image = image
        self.__other = other

    # The exact game_node2d.py shape: a private (name-mangled) nullable attribute, a guard-clause
    # early return narrowing it, then -- a few statements later, inside a NESTED `if` whose own
    # condition tests a DIFFERENT, unrelated attribute -- a read of the narrowed attribute as a
    # CALL ARGUMENT, immediately followed by a second read of it as an intermediate local's
    # initializer, for comparison.
    def resolve_as_call_arg(self) -> int:
        if self.__image is None:
            return -1
        if self.__other:
            value = consume(self.__image)
            also: Holder = self.__image
            return value + also.tag
        return -2

    # Same shape but the FIRST narrowed read goes through an intermediate local rather than
    # straight into a call's argument position -- isolates whether argument-position specifically
    # matters (it doesn't; both reads go through the same narrowed_stack_ check).
    def resolve_via_local_first(self) -> int:
        if self.__image is None:
            return -1
        if self.__other:
            img: Holder = self.__image
            return consume(img)
        return -2

    # Contrast case: the nested `if`'s own condition DOES mention the narrowed attribute --
    # already worked before this fix (compute_narrowing's then-branch path), included to confirm
    # the fix doesn't regress it.
    def resolve_nested_condition_mentions_it(self) -> int:
        if self.__image is None:
            return -1
        if self.__image.tag > 0:
            return consume(self.__image)
        return -2

    # Guard clause spelled as `if not self.__attr: return` (UnaryOp-Not over a bare truthy
    # attribute test) instead of `is None` -- compute_narrowing_if_false's UnaryOp branch
    # delegates to compute_narrowing, which needed the same narrowed_type fix.
    def resolve_via_not_guard(self) -> int:
        if not self.__image:
            return -1
        if self.__other:
            return consume(self.__image)
        return -2


class PlainAttrGuard:
    _image: Holder | None
    _other: bool

    def __init__(self, image: Holder | None, other: bool) -> None:
        self._image = image
        self._other = other

    # Non-mangled (single-underscore, protected) attribute, otherwise the identical shape --
    # isolates whether double-underscore name mangling specifically matters (it doesn't;
    # narrowing_key_for_expr uses the Attribute node's literal `attr` field either way).
    def resolve_as_call_arg(self) -> int:
        if self._image is None:
            return -1
        if self._other:
            value = consume(self._image)
            also: Holder = self._image
            return value + also.tag
        return -2


def test_mangled_call_arg_narrowed() -> None:
    g = MangledGuard(Holder(5), True)
    assert g.resolve_as_call_arg() == 10


def test_mangled_via_local_first_narrowed() -> None:
    g = MangledGuard(Holder(5), True)
    assert g.resolve_via_local_first() == 5


def test_mangled_nested_condition_mentions_it() -> None:
    g = MangledGuard(Holder(5), True)
    assert g.resolve_nested_condition_mentions_it() == 5


def test_mangled_not_guard_narrowed() -> None:
    g = MangledGuard(Holder(5), True)
    assert g.resolve_via_not_guard() == 5


def test_mangled_guard_short_circuits() -> None:
    g = MangledGuard(None, True)
    assert g.resolve_as_call_arg() == -1


def test_plain_attr_call_arg_narrowed() -> None:
    g = PlainAttrGuard(Holder(9), True)
    assert g.resolve_as_call_arg() == 18


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_mangled_call_arg_narrowed, test_mangled_call_arg_narrowed.__name__)
    registry.add_test_method(test_mangled_via_local_first_narrowed, test_mangled_via_local_first_narrowed.__name__)
    registry.add_test_method(
        test_mangled_nested_condition_mentions_it, test_mangled_nested_condition_mentions_it.__name__
    )
    registry.add_test_method(test_mangled_not_guard_narrowed, test_mangled_not_guard_narrowed.__name__)
    registry.add_test_method(test_mangled_guard_short_circuits, test_mangled_guard_short_circuits.__name__)
    registry.add_test_method(test_plain_attr_call_arg_narrowed, test_plain_attr_call_arg_narrowed.__name__)
