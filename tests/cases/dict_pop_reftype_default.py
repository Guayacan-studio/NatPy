# natpy-test: kind=case expect=run
# summary: dict[K, V].pop(key, default)/dict[K, V].get(key, default) for a reference-category V
#   (a plain class) -- formerly known-gaps.md's dict.pop entry. The 2-argument form of both
#   methods used to always emit a bare std::optional<Ref<V>> call result, which fit neither the
#   NullableRef<V> return shape (omitted default, or an explicit None default) nor the plain
#   Ref<V> return shape (a concrete non-None default) -- all three call shapes failed to compile.
#   Fixed at the root: dict[K, V]'s own generated C++ method now declares its `V | None` return/
#   parameter storage as NatPy::rt::NullableOfT<V> (object.h), which resolves to the correctly-
#   ABI-matching NullableRef<U> when V substitutes to a Reference-category Ref<U>, instead of
#   always std::optional<V>; checker.cpp additionally narrows the checked return type away from
#   nullable for exactly this dict.get/.pop shape when the call's own default argument is
#   provably non-None, and emit_source.cpp unwraps the still-nullable-shaped raw call result to
#   match. Matches a real game's grid_group.py `self._items.pop(sprite, None)`.
from __future__ import annotations
from test_registry import ITestRegistry


class Sprite:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


def pop_with_sprite_default(items: dict[int, Sprite], key: int, default: Sprite) -> Sprite:
    return items.pop(key, default)


def pop_with_none_default(items: dict[int, Sprite], key: int) -> Sprite | None:
    return items.pop(key, None)


def pop_omitted(items: dict[int, Sprite], key: int) -> Sprite | None:
    return items.pop(key)


def get_with_sprite_default(items: dict[int, Sprite], key: int, default: Sprite) -> Sprite:
    return items.get(key, default)


def get_with_none_default(items: dict[int, Sprite], key: int) -> Sprite | None:
    return items.get(key, None)


def test_dict_pop_reftype_concrete_default() -> None:
    fallback = Sprite("fallback")
    items: dict[int, Sprite] = {1: Sprite("a")}
    present = pop_with_sprite_default(items, 1, fallback)
    assert present.name == "a"
    assert 1 not in items
    absent = pop_with_sprite_default(items, 1, fallback)
    assert absent is fallback


def test_dict_pop_reftype_none_default() -> None:
    items: dict[int, Sprite] = {1: Sprite("a")}
    present = pop_with_none_default(items, 1)
    assert present is not None
    assert present.name == "a"
    assert 1 not in items
    absent = pop_with_none_default(items, 99)
    assert absent is None


def test_dict_pop_reftype_omitted_default() -> None:
    # Only the present-key case is exercised here: NatPy has no *args-arity overload to tell
    # "pop(key)" apart from "pop(key, None)" (natpy_stdlib/builtins.py's dict.pop docstring), so a
    # missing key with the default omitted returns None instead of CPython's real KeyError --
    # documented, pre-existing, unrelated to this fix. This differential fixture also runs under
    # the real CPython oracle (tests/harness/run_tests.py), which genuinely raises there, so the
    # missing-key omitted-default shape can't be asserted on here without diverging backends.
    items: dict[int, Sprite] = {1: Sprite("a")}
    present = pop_omitted(items, 1)
    assert present is not None
    assert present.name == "a"
    assert 1 not in items


def test_dict_get_reftype_concrete_default() -> None:
    fallback = Sprite("fallback")
    items: dict[int, Sprite] = {1: Sprite("a")}
    present = get_with_sprite_default(items, 1, fallback)
    assert present.name == "a"
    assert 1 in items  # get() never removes the key
    absent = get_with_sprite_default(items, 99, fallback)
    assert absent is fallback


def test_dict_get_reftype_none_default() -> None:
    items: dict[int, Sprite] = {1: Sprite("a")}
    present = get_with_none_default(items, 1)
    assert present is not None
    assert present.name == "a"
    absent = get_with_none_default(items, 99)
    assert absent is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_dict_pop_reftype_concrete_default,
                              test_dict_pop_reftype_concrete_default.__name__)
    registry.add_test_method(test_dict_pop_reftype_none_default, test_dict_pop_reftype_none_default.__name__)
    registry.add_test_method(test_dict_pop_reftype_omitted_default, test_dict_pop_reftype_omitted_default.__name__)
    registry.add_test_method(test_dict_get_reftype_concrete_default,
                              test_dict_get_reftype_concrete_default.__name__)
    registry.add_test_method(test_dict_get_reftype_none_default, test_dict_get_reftype_none_default.__name__)
