# natpy-test: kind=case expect=run
# summary: a `Callable[...]`-typed value that gets boxed to `object` (stored in a `dict[str,
#   object]` bag, or handed to something typed `object`) must still compile and hash correctly.
#   `Boxed<T>::natpy_dynamic_hash` requires every boxed `T` to route through `PythonHasher`/
#   `natpy_boxed_hash`, but `std::function` (what a `Callable` lowers to) has no `operator==`/hash
#   of its own -- this used to be a hard compile error the moment a `Callable` reached an
#   `object`-typed slot, even when nothing in the program ever actually hashed that value. Fixed
#   by giving `PythonHasher` a `std::function` overload mirroring `PythonEquator`'s existing
#   identity-based Callable equality: a plain function hashes by its function-pointer target, a
#   bound method by its (receiver, trampoline) identity pair (matching CPython's own
#   identity-based hash for functions/bound methods). An arbitrary lambda/closure (no representable
#   identity once erased into `std::function`, same limitation PythonEquator's Callable overload
#   already documents for `==`) raises instead of silently returning an inconsistent hash -- not
#   exercised in this file since that deviates from real CPython (where every callable, lambdas
#   included, is hashable by identity) and this fixture's `expect=run` is CPython-oracle-compared;
#   verified manually instead, same as the equality overload's own untested raise branch.
# exercises: runtime/include/natpy_rt/collections.h PythonHasher's Callable overload,
#   runtime/include/natpy_rt/detail/object_refcount.h Boxed<T>::natpy_dynamic_hash

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


def twice(x: int) -> int:
    return x * 2


class Counter:
    total: int

    def __init__(self, start: int) -> None:
        self.total = start

    def add(self, x: int) -> int:
        self.total = self.total + x
        return self.total


def test_plain_function_boxed_to_object_in_dict() -> None:
    bag: dict[str, object] = {}
    fn: Callable[[int], int] = twice
    bag["cb"] = fn
    assert "cb" in bag
    assert len(bag) == 1


def test_plain_function_hash_consistent_with_equality() -> None:
    bag: dict[str, object] = {}
    a: Callable[[int], int] = twice
    b: Callable[[int], int] = twice
    bag["a"] = a
    bag["b"] = b
    assert hash(bag["a"]) == hash(bag["b"])
    assert a == b


def test_bound_method_boxed_to_object_in_dict() -> None:
    c: Counter = Counter(0)
    bag: dict[str, object] = {}
    m1: Callable[[int], int] = c.add
    m2: Callable[[int], int] = c.add
    bag["m1"] = m1
    bag["m2"] = m2
    assert hash(bag["m1"]) == hash(bag["m2"])
    assert m1 == m2


def test_bound_method_different_receiver_hash_can_differ() -> None:
    a: Counter = Counter(0)
    b: Counter = Counter(0)
    bag: dict[str, object] = {}
    bag["ma"] = a.add
    bag["mb"] = b.add
    # different receivers: not required to differ, but must not crash and must stay consistent
    # with equality -- unequal callables here, so this must not incorrectly claim equal hashing
    # would matter for a real `==` check, which we assert directly:
    assert not (a.add == b.add)


class ButtonLike:
    """Mirrors a real game's `Button.action_callback` shape (a `Callable[[], None] | None`
    property): NatPy's `@property` always lowers to a `_Property[I, V, S]` (builtins.py) whose
    `__get__`/`__set__` are declared `object`-typed regardless of `V`, so a compiled class's
    vtable instantiates `Boxed<std::optional<std::function<void()>>>` -- and therefore its
    `natpy_dynamic_hash` -- the moment such a property is merely DECLARED, whether or not the
    program ever calls `hash()` on it. This is the exact shape that originally failed to compile."""

    __action: Callable[[], None] | None

    def __init__(self) -> None:
        self.__action = None

    @property
    def action_callback(self) -> Callable[[], None] | None:
        return self.__action

    @action_callback.setter
    def action_callback(self, value: Callable[[], None] | None) -> None:
        self.__action = value


def test_optional_callable_property_compiles_and_runs() -> None:
    b: ButtonLike = ButtonLike()
    assert b.action_callback is None
    fired: list[int] = []

    def on_click() -> None:
        fired.append(1)

    b.action_callback = on_click
    current: Callable[[], None] | None = b.action_callback
    assert current is not None
    current()
    assert fired == [1]


def test_optional_callable_field_boxed_to_object() -> None:
    holder: dict[str, object] = {}
    maybe_fn: Callable[[int], int] | None = twice
    assert maybe_fn is not None
    holder["k"] = maybe_fn
    assert holder["k"] is not None
    assert hash(holder["k"]) == hash(maybe_fn)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_plain_function_boxed_to_object_in_dict, test_plain_function_boxed_to_object_in_dict.__name__)
    registry.add_test_method(
        test_plain_function_hash_consistent_with_equality, test_plain_function_hash_consistent_with_equality.__name__
    )
    registry.add_test_method(test_bound_method_boxed_to_object_in_dict, test_bound_method_boxed_to_object_in_dict.__name__)
    registry.add_test_method(
        test_bound_method_different_receiver_hash_can_differ, test_bound_method_different_receiver_hash_can_differ.__name__
    )
    registry.add_test_method(test_optional_callable_property_compiles_and_runs, test_optional_callable_property_compiles_and_runs.__name__)
    registry.add_test_method(test_optional_callable_field_boxed_to_object, test_optional_callable_field_boxed_to_object.__name__)
