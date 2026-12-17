# natpy-test: kind=case expect=run
# summary: `Sequence[T].__getitem__` (and inherited `__getitem__`) must resolve its
#   return type through the subscripted annotation's concrete args, not leave it as
#   a bare, unresolved type param -- regression for a real game's animation_data.py
#   `split()` workaround (indexing a `Sequence[int]` param used directly as a slice
#   bound, which requires exactly `int`, not an unresolved `T`).
# exercises: 05-stdlib/collections.md, 01-type-system/generics.md

from __future__ import annotations
from typing import Sequence
from test_registry import ITestRegistry


def slice_between(key_frames: Sequence[int], values: list[int]) -> list[int]:
    # `key_frames[i]` must type as `int` (not `T`) to be usable as a slice bound.
    return values[key_frames[0]:key_frames[1]]


def test_sequence_getitem_as_slice_bound() -> None:
    marks: list[int] = [1, 3]
    values: list[int] = [10, 20, 30, 40, 50]
    marks_seq: Sequence[int] = marks
    result: list[int] = slice_between(marks_seq, values)
    assert len(result) == 2
    assert result[0] == 20
    assert result[1] == 30


def test_sequence_getitem_element_used_arithmetically() -> None:
    nums: list[int] = [5, 7, 9]
    nums_seq: Sequence[int] = nums
    total: int = nums_seq[0] + nums_seq[1] + nums_seq[2]
    assert total == 21


class IndexPairBase[T]:
    _a: T
    _b: T

    def __init__(self, a: T, b: T) -> None:
        self._a = a
        self._b = b

    def __getitem__(self, index: int) -> T:
        if index == 0:
            return self._a
        return self._b


def test_user_generic_class_getitem_as_slice_bound() -> None:
    # `pair[0]`/`pair[1]` must type as `int` -- `__getitem__` is declared on
    # `IndexPairBase[T]` itself, with `T` fixed to `int` only by the
    # subscripted `IndexPairBase[int]` variable annotation below, same class
    # of bug as the bare `Sequence[int]` case above but via an ordinary user
    # generic class instead of the stdlib.
    pair: IndexPairBase[int] = IndexPairBase(1, 3)
    values: list[int] = [10, 20, 30, 40, 50]
    result: list[int] = values[pair[0]:pair[1]]
    assert len(result) == 2
    assert result[0] == 20
    assert result[1] == 30


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_sequence_getitem_as_slice_bound, test_sequence_getitem_as_slice_bound.__name__)
    registry.add_test_method(
        test_sequence_getitem_element_used_arithmetically, test_sequence_getitem_element_used_arithmetically.__name__
    )
    registry.add_test_method(
        test_user_generic_class_getitem_as_slice_bound, test_user_generic_class_getitem_as_slice_bound.__name__
    )
