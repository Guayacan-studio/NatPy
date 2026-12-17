# natpy-test: kind=case expect=run
# summary: item assignment and deletion through a type parameter bound to MutableSequence, and on array/list/bytearray/dict receivers
# exercises: 03-semantics/operators-dunders.md, 01-type-system/generics.md, 02-runtime-library/collections.md

from __future__ import annotations
from test_registry import ITestRegistry
from array import array
from typing import MutableSequence


def zero_all[T: MutableSequence[int]](seq: T) -> T:
    for i in range(len(seq)):
        seq[i] = 0
    return seq


def drop_first[T: MutableSequence[int]](seq: T) -> T:
    del seq[0]
    return seq


def set_last(seq: MutableSequence[int], v: int) -> None:
    seq[-1] = v


def test_bound_type_parameter() -> None:
    assert zero_all([3, 4, 5]) == [0, 0, 0]
    assert drop_first([3, 4, 5]) == [4, 5]
    ba = zero_all(bytearray(b"\x01\x02"))
    assert ba == bytearray(2)
    assert drop_first(bytearray(b"\x01\x02")) == bytearray(b"\x02")
    arr = zero_all(array("i", [7, 8, 9]))
    assert arr.tolist() == [0, 0, 0]
    assert drop_first(array("i", [7, 8, 9])).tolist() == [8, 9]


def test_concrete_receivers() -> None:
    a = array("i", [1, 2, 3])
    a[1] = 20
    a[-1] = 30
    del a[0]
    assert a.tolist() == [20, 30]
    lst = [1, 2, 3]
    lst[0] = 10
    del lst[1]
    assert lst == [10, 3]
    d: dict[str, int] = {"a": 1, "b": 2}
    d["a"] = 5
    del d["b"]
    assert d == {"a": 5}
    seq: MutableSequence[int] = [1, 2]
    set_last(seq, 9)
    assert list(seq) == [1, 9]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bound_type_parameter, test_bound_type_parameter.__name__)
    registry.add_test_method(test_concrete_receivers, test_concrete_receivers.__name__)
