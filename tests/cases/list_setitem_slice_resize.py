# natpy-test: kind=case expect=run
# summary: regression coverage for `target[a:b] = values` on a `list[T]`
#   when `len(values) != b - a` -- growing or shrinking the list. Previously silently corrupted
#   the list under the default SGCL/GC backend only (--no-gc, which backs list[T] with a plain
#   std::vector, was always correct); the GC backend's sgcl::vector -- vendored at
#   third_party/sgcl -- backs list[T]'s storage instead (runtime/include/natpy_rt/
#   collections.h's ListStorage<T> alias).
# exercises: list[T]'s native `setitem(Slice, list)` fast path (runtime/python/natpy_stdlib/
#   builtins.py) delegating to sgcl::vector::erase()+insert() (third_party/sgcl/sgcl/vector.h)
#   for a step-1 slice assignment whose replacement length differs from the erased range.
#   Root cause (now fixed in the vendored sgcl::vector::_move): when inserting more new
#   elements than the count of old elements at/after the insertion point, _move's shift loop
#   correctly move-constructs every surviving old element into its new slot, but the trailing
#   cleanup `_destruct(ptr + pos, ptr + pos + offset)` unconditionally destructed a full
#   `offset`-wide range starting at `pos` -- even the portion past the vector's old `size()`
#   that had never been constructed at all -- silently decrementing size for slots that were
#   never live and undercounting the vector's length after the shift.

from __future__ import annotations
from test_registry import ITestRegistry


def test_setitem_slice_grow_middle() -> None:
    items: list[int] = [1, 2, 3]
    items[1:2] = [10, 11, 12]
    assert items == [1, 10, 11, 12, 3]


def test_setitem_slice_grow_near_end() -> None:
    # Replacement count (2) exceeds the number of old elements at/after the slice start (1) --
    # the exact shape that tripped sgcl::vector::_move's destruct-width bug.
    items: list[int] = [1, 2, 3]
    items[2:3] = [20, 21]
    assert items == [1, 2, 20, 21]


def test_setitem_slice_shrink_middle() -> None:
    items: list[int] = [1, 2, 3, 4, 5]
    items[1:4] = [9, 9]
    assert items == [1, 9, 9, 5]


def test_setitem_slice_shrink_to_one() -> None:
    items: list[int] = [1, 2, 3, 4, 5]
    items[1:4] = [99]
    assert items == [1, 99, 5]


def test_setitem_slice_replace_with_empty() -> None:
    items: list[int] = [1, 2, 3, 4, 5]
    items[1:4] = []
    assert items == [1, 5]


class Item:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value


def test_setitem_slice_grow_on_ref_tracked_list() -> None:
    # A list of reference-counted/GC-tracked elements, growing through a slice store.
    items: list[Item] = []
    items.append(Item(1))
    items.append(Item(2))
    items.append(Item(3))
    items[1:2] = [Item(10), Item(11), Item(12)]
    assert len(items) == 5
    values: list[int] = [x.value for x in items]
    assert values == [1, 10, 11, 12, 3]


def test_setitem_slice_shrink_on_ref_tracked_list() -> None:
    items: list[Item] = []
    items.append(Item(1))
    items.append(Item(2))
    items.append(Item(3))
    items.append(Item(4))
    items.append(Item(5))
    items[1:4] = [Item(99)]
    assert len(items) == 3
    values: list[int] = [x.value for x in items]
    assert values == [1, 99, 5]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_setitem_slice_grow_middle, test_setitem_slice_grow_middle.__name__)
    registry.add_test_method(test_setitem_slice_grow_near_end, test_setitem_slice_grow_near_end.__name__)
    registry.add_test_method(test_setitem_slice_shrink_middle, test_setitem_slice_shrink_middle.__name__)
    registry.add_test_method(test_setitem_slice_shrink_to_one, test_setitem_slice_shrink_to_one.__name__)
    registry.add_test_method(
        test_setitem_slice_replace_with_empty, test_setitem_slice_replace_with_empty.__name__
    )
    registry.add_test_method(
        test_setitem_slice_grow_on_ref_tracked_list,
        test_setitem_slice_grow_on_ref_tracked_list.__name__,
    )
    registry.add_test_method(
        test_setitem_slice_shrink_on_ref_tracked_list,
        test_setitem_slice_shrink_on_ref_tracked_list.__name__,
    )
