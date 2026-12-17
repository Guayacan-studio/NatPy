# natpy-test: kind=case expect=run
# summary: `items or ()` -- an empty tuple as the fallback of a value-preserving `or` takes the element type of
#   the other operand, meeting an `Iterable[T] | None` at `Iterable[T]` (inside a generic class's `__init__`),
#   a `tuple[int, ...] | None` at `tuple[int, ...]` and a `list[int] | None` at
#   `Sequence[int]`, each with a value and with None
# exercises: 02-runtime-library/tuple.md
from __future__ import annotations

from typing import Iterable

from test_registry import ITestRegistry


class Items[T]:
    _items: list[T]

    def __init__(self, items: Iterable[T] | None = None) -> None:
        self._items = list(items or ())

    def __len__(self) -> int:
        return len(self._items)

    def __getitem__(self, i: int) -> T:
        return self._items[i]


def from_iterable(items: Iterable[int] | None) -> list[int]:
    return list(items or ())


def from_var_tuple(items: tuple[int, ...] | None) -> int:
    total = 0
    for x in items or ():
        total += x
    return total


def from_list(items: list[int] | None) -> int:
    return len(items or ())


def test_generic_class_init() -> None:
    assert len(Items[int]([1, 2])) == 2
    assert len(Items[str]()) == 0
    assert Items[str](["a"])[0] == "a"


def test_iterable_or_empty_tuple() -> None:
    assert from_iterable([3, 4]) == [3, 4]
    assert from_iterable(None) == []


def test_var_tuple_or_empty_tuple() -> None:
    assert from_var_tuple((1, 2, 3)) == 6
    assert from_var_tuple(None) == 0


def test_list_or_empty_tuple() -> None:
    assert from_list([1]) == 1
    assert from_list(None) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_class_init, test_generic_class_init.__name__)
    registry.add_test_method(test_iterable_or_empty_tuple, test_iterable_or_empty_tuple.__name__)
    registry.add_test_method(test_var_tuple_or_empty_tuple, test_var_tuple_or_empty_tuple.__name__)
    registry.add_test_method(test_list_or_empty_tuple, test_list_or_empty_tuple.__name__)
