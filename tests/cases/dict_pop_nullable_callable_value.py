# natpy-test: kind=case expect=run
# summary: dict[K, Callable[...] | None].pop(key)/.pop(key, default)/.get(key)/.get(key, default) --
#   V (the dict's own value type) is ALREADY nullable here, unlike dict_pop_reftype_default.py's
#   plain-class V (which pop/get's own `V | None` return makes nullable). dict is a genuine C++
#   class template (`template<typename K, typename V> class dict`), and V's concrete instantiation
#   for an already-nullable Callable is itself the nullable-shaped storage
#   (`std::optional<std::function<...>>`) -- but pop/get's declared `(key, default_value: V | None =
#   None) -> V | None` signature (natpy_stdlib/builtins.py) always wraps its still-generic type
#   parameter in ANOTHER std::optional (type_mapping.cpp's cpp_storage_type, is_type_param branch,
#   deliberately category-blind), producing a genuine C++ double-optional at the raw call site. The
#   compiler's existing dict.get/.pop return-nullability narrowing (checker.cpp, formerly
#   known-gaps.md's dict.pop entry) only bridged the single-layer Reference-category ABI mismatch
#   for a NON-nullable V -- it mis-emitted invalid C++ for this shape (a bogus `Ref<None>` template
#   argument and a stray `template<>`), since `Callable` is tagged TypeCategory::Reference despite
#   its std::optional-based storage. Fixed by making the checker's narrowing category-agnostic when
#   V is already nullable (a new is_double_optional_dict_get_pop_call annotation, flattened via
#   object.h's flatten_optional_type_param) and by excluding Callable/tuple from the
#   Reference-category conversion path entirely regardless of V's own nullability. A sibling bug in
#   emit_assign's `d[key] = None` codegen (checked `category == TypeCategory::Value` instead of the
#   existing is_optional_storage() helper, missing Callable/tuple's identical carve-out) stored an
#   ENGAGED std::optional wrapping an empty std::function instead of a disengaged std::nullopt for
#   `d[key] = None` against a nullable-Callable-valued dict -- fixed alongside it, in the same
#   codegen file, using the same root-cause category check. Matches a real game's
#   PresentationHostNode._callbacks: dict[FrameworkElement, TModalResultCallback | None].
#   The missing-key, omitted-default 1-arg pop() shape (`d.pop("missing")` on an empty dict) is
#   deliberately not covered here, mirroring dict_pop_reftype_default.py's identical omission: NatPy
#   has no *args-arity overload to tell "pop(key)" apart from "pop(key, None)", so a missing key with
#   the default omitted returns None instead of CPython's real KeyError -- a documented,
#   pre-existing, unrelated deviation that would fail this fixture's own CPython oracle run.
# exercises: 04-compiler-internals/known-gaps.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


def call_it(cb: Callable[[int], int], x: int) -> int:
    return cb(x)


def double(x: int) -> int:
    return x * 2


def triple(x: int) -> int:
    return x * 3


def test_pop_one_arg_present_key_real_callback() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    d["a"] = double
    result: Callable[[int], int] | None = d.pop("a")
    assert result is not None
    assert call_it(result, 5) == 10
    assert "a" not in d


def test_pop_one_arg_present_key_none_value() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    d["a"] = None
    result: Callable[[int], int] | None = d.pop("a")
    assert result is None
    assert "a" not in d


def test_pop_two_arg_none_default_present_key() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    d["a"] = double
    result: Callable[[int], int] | None = d.pop("a", None)
    assert result is not None
    assert call_it(result, 5) == 10


def test_pop_two_arg_none_default_absent_key() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    result: Callable[[int], int] | None = d.pop("missing", None)
    assert result is None


def test_pop_two_arg_concrete_default_present_key_returns_stored_value() -> None:
    # CPython's real pop(key, default) semantics: a present key returns its own stored value,
    # even one that is None, ignoring the default entirely -- the default is only used when the
    # key is absent.
    d: dict[str, Callable[[int], int] | None] = {}
    d["a"] = None
    result: Callable[[int], int] | None = d.pop("a", triple)
    assert result is None


def test_pop_two_arg_concrete_default_absent_key() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    result: Callable[[int], int] | None = d.pop("missing", triple)
    assert result is not None
    assert call_it(result, 5) == 15


def test_get_one_arg_present_key_real_callback() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    d["a"] = double
    result: Callable[[int], int] | None = d.get("a")
    assert result is not None
    assert call_it(result, 5) == 10
    assert "a" in d  # get() never removes the key


def test_get_one_arg_present_key_none_value() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    d["a"] = None
    result: Callable[[int], int] | None = d.get("a")
    assert result is None
    assert "a" in d


def test_get_one_arg_absent_key() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    result: Callable[[int], int] | None = d.get("missing")
    assert result is None


def test_get_two_arg_none_default_absent_key() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    result: Callable[[int], int] | None = d.get("missing", None)
    assert result is None


def test_get_two_arg_concrete_default_absent_key() -> None:
    d: dict[str, Callable[[int], int] | None] = {}
    result: Callable[[int], int] | None = d.get("missing", triple)
    assert result is not None
    assert call_it(result, 5) == 15


def test_setitem_none_into_nullable_callable_value_stays_none() -> None:
    # Regression guard for the sibling emit_assign bug this fixture's own module docstring
    # describes: `d[key] = None` must store a genuinely-empty (disengaged) optional, not an
    # engaged optional wrapping an empty std::function -- verified indirectly through pop/get
    # above (they would return a truthy-but-empty callable otherwise), and directly here via
    # plain containment/read-back.
    d: dict[str, Callable[[int], int] | None] = {}
    d["a"] = None
    assert "a" in d
    assert d["a"] is None


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_pop_one_arg_present_key_real_callback,
                              test_pop_one_arg_present_key_real_callback.__name__)
    registry.add_test_method(test_pop_one_arg_present_key_none_value,
                              test_pop_one_arg_present_key_none_value.__name__)
    registry.add_test_method(test_pop_two_arg_none_default_present_key,
                              test_pop_two_arg_none_default_present_key.__name__)
    registry.add_test_method(test_pop_two_arg_none_default_absent_key,
                              test_pop_two_arg_none_default_absent_key.__name__)
    registry.add_test_method(test_pop_two_arg_concrete_default_present_key_returns_stored_value,
                              test_pop_two_arg_concrete_default_present_key_returns_stored_value.__name__)
    registry.add_test_method(test_pop_two_arg_concrete_default_absent_key,
                              test_pop_two_arg_concrete_default_absent_key.__name__)
    registry.add_test_method(test_get_one_arg_present_key_real_callback,
                              test_get_one_arg_present_key_real_callback.__name__)
    registry.add_test_method(test_get_one_arg_present_key_none_value,
                              test_get_one_arg_present_key_none_value.__name__)
    registry.add_test_method(test_get_one_arg_absent_key, test_get_one_arg_absent_key.__name__)
    registry.add_test_method(test_get_two_arg_none_default_absent_key,
                              test_get_two_arg_none_default_absent_key.__name__)
    registry.add_test_method(test_get_two_arg_concrete_default_absent_key,
                              test_get_two_arg_concrete_default_absent_key.__name__)
    registry.add_test_method(test_setitem_none_into_nullable_callable_value_stays_none,
                              test_setitem_none_into_nullable_callable_value_stays_none.__name__)
