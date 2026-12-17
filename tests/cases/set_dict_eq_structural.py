# natpy-test: kind=case expect=run
"""Formerly known-gaps.md #8: set/dict `==` always compared unequal, even for identical contents,
because neither class declared its own `__eq__` -- PythonEquator's reference-type overload falls
back to pointer-identity comparison whenever a class has no compiled `__eq__` (dunder_concepts.h's
NatpyHasDunderEq). Fixed by giving both classes a real `__eq__` in natpy_stdlib/builtins.py:
set[T]'s is pure-Python membership (order-independent, no explicit element comparator needed since
`in` already routes through the hash-table storage's own PythonEquator-keyed lookup); dict[K, V]'s
additionally compares each value explicitly via PythonEquator (mirrors list[T].__eq__), since a
generic V may be a reference category with no plain `==` operator at that type-parameter level.
len()/in/indexing already reported correct contents on both sides; only __eq__ itself was wrong.

Follow-up regression (collections.h's PythonEquator, not builtins.py): giving dict[K, V] a real
__eq__ meant every concrete dict<K, V> instantiation now needs PythonEquator to compile for its own
V -- not merely when a program actually calls `==` on that instance. dict is a polymorphic,
GC-tracked class template, and (like any virtual method of such a class -- see collections.h's own
Overload D/H comments) __eq__ gets instantiated the moment ANY instance of that concrete dict<K, V>
is constructed, same as a real C++ vtable needs every override's address up front (this is why a
dict's own V never otherwise needs to be hashable -- only K does -- but __eq__ newly demands V be
comparable too, for every V that exists anywhere in the program, used or not). PythonEquator already
covered `std::function` (Overload H, for a plain `Callable[...]` value) but had no overload for
`std::optional<T>` -- the lowering of a value-category Optional (`Optional[Callable[...]]`, as
opposed to `Optional[SomeRefClass]`'s `NullableRef<T>`) -- so merely declaring
`dict[K, Optional[Callable[...]]]` anywhere, even with `==` never called on it, was a hard compile
error (this broke a real game's real
`PresentationHostNode._callbacks: dict[FrameworkElement, TModalResultCallback | None]`). Fixed by
adding a generic `std::optional<T>` overload to PythonEquator that recurses through `(*this)` for
present values, mirroring the existing `NullableRef<T>` overload. The test below holds such a field
and never compares it -- it only guards against the class failing to compile at all.

(set[T] has no equivalent case: unlike a dict's V, a set's T must already be hashable to be usable
for `add`/`in` at all -- `Optional[Callable[...]]` isn't hashable today regardless of this fix,
PythonHasher has no `std::function` overload -- known-gaps.md territory of its own, not this bug.)"""
from __future__ import annotations
from typing import Callable, Optional
from test_registry import ITestRegistry


class HolderWithUncomparableDictValue:
    # V (`Optional[Callable[[int], None]]`) has no PythonLess/plain `==` at this generic
    # type-parameter level -- this field must still compile even though nothing here ever
    # compares two `_callbacks` dicts (see this file's module docstring for the regression).
    _callbacks: dict[int, Optional[Callable[[int], None]]]

    def __init__(self) -> None:
        self._callbacks = {}

    def register(self, key: int, cb: Optional[Callable[[int], None]]) -> None:
        self._callbacks[key] = cb


def test_set_eq_identical_contents() -> None:
    a: set[int] = {0, 1, 4, 9}
    b: set[int] = {0, 1, 4, 9}
    assert len(a) == len(b) == 4
    assert a == b


def test_set_eq_ignores_insertion_order() -> None:
    a: set[int] = {0, 1, 4, 9}
    b: set[int] = {9, 4, 1, 0}
    assert a == b


def test_set_eq_different_contents() -> None:
    a: set[int] = {0, 1, 4, 9}
    b: set[int] = {0, 1, 4}
    assert a != b


def test_dict_eq_identical_contents() -> None:
    a: dict[int, int] = {0: 0, 1: 1}
    b: dict[int, int] = {0: 0, 1: 1}
    assert len(a) == len(b) == 2
    assert a == b


def test_dict_eq_ignores_insertion_order() -> None:
    a: dict[int, int] = {0: 0, 1: 1}
    b: dict[int, int] = {1: 1, 0: 0}
    assert a == b


def test_dict_eq_different_values() -> None:
    a: dict[int, int] = {0: 0, 1: 1}
    b: dict[int, int] = {0: 0, 1: 99}
    assert a != b


def test_dict_eq_different_keys() -> None:
    a: dict[int, int] = {0: 0, 1: 1}
    b: dict[int, int] = {0: 0}
    assert a != b


def test_dict_field_with_uncomparable_value_never_compared() -> None:
    holder: HolderWithUncomparableDictValue = HolderWithUncomparableDictValue()
    holder.register(1, None)
    holder.register(2, lambda x: None)
    assert len(holder._callbacks) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_set_eq_identical_contents, test_set_eq_identical_contents.__name__)
    registry.add_test_method(test_set_eq_ignores_insertion_order, test_set_eq_ignores_insertion_order.__name__)
    registry.add_test_method(test_set_eq_different_contents, test_set_eq_different_contents.__name__)
    registry.add_test_method(test_dict_eq_identical_contents, test_dict_eq_identical_contents.__name__)
    registry.add_test_method(test_dict_eq_ignores_insertion_order, test_dict_eq_ignores_insertion_order.__name__)
    registry.add_test_method(test_dict_eq_different_values, test_dict_eq_different_values.__name__)
    registry.add_test_method(test_dict_eq_different_keys, test_dict_eq_different_keys.__name__)
    registry.add_test_method(
        test_dict_field_with_uncomparable_value_never_compared,
        test_dict_field_with_uncomparable_value_never_compared.__name__,
    )
