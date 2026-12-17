# natpy-test: kind=case expect=run
# summary: regression coverage for `del target[a:b]` on a list[T] --
#   previously compiled to `__delitem__(0)`, ignoring the slice bounds entirely
# exercises: list[T]'s dedicated native `delitem(Slice)` fast path in the Delete statement
#   codegen, mirroring the existing `base[a:b] = values` fast path

from __future__ import annotations
from test_registry import ITestRegistry


def test_del_slice_middle() -> None:
    items: list[int] = [1, 2, 3, 4, 5]
    del items[1:3]
    assert items == [1, 4, 5]


def test_del_slice_from_start() -> None:
    items: list[int] = [1, 2, 3, 4, 5]
    del items[:2]
    assert items == [3, 4, 5]


def test_del_slice_to_end() -> None:
    items: list[int] = [1, 2, 3, 4, 5]
    del items[3:]
    assert items == [1, 2, 3]


def test_del_slice_full() -> None:
    items: list[int] = [1, 2, 3]
    del items[:]
    assert len(items) == 0


def test_del_slice_empty_range() -> None:
    items: list[int] = [1, 2, 3]
    del items[1:1]
    assert items == [1, 2, 3]


def test_del_slice_stepped() -> None:
    items: list[int] = [1, 2, 3, 4, 5, 6]
    del items[::2]
    assert items == [2, 4, 6]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_del_slice_middle, test_del_slice_middle.__name__)
    registry.add_test_method(test_del_slice_from_start, test_del_slice_from_start.__name__)
    registry.add_test_method(test_del_slice_to_end, test_del_slice_to_end.__name__)
    registry.add_test_method(test_del_slice_full, test_del_slice_full.__name__)
    registry.add_test_method(test_del_slice_empty_range, test_del_slice_empty_range.__name__)
    registry.add_test_method(test_del_slice_stepped, test_del_slice_stepped.__name__)
