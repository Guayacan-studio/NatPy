# natpy-test: kind=case expect=run
# summary: copy.deepcopy -- the recursive-copy compiler intrinsic over
#   primitives, list/dict/tuple containers, and @dataclass instances
#   (including nested dataclasses and mutable dataclass fields)
# exercises: runtime/python/natpy_stdlib/copy.py, 01-type-system/dataclasses.md's
#   field-order primitive

from __future__ import annotations
from test_registry import ITestRegistry
from copy import deepcopy
from dataclasses import dataclass
from natpy import value_type


# ---- fixtures ----

@dataclass
class DcBasket:
    label: str
    items: list[int]


@dataclass(frozen=True)
@value_type
class DcPoint:
    x: int
    y: int


@dataclass
class DcRecord:
    value: int
    child: DcPoint


# `list[T]` has no `__eq__` (collections.md) -- every comparison below is
# element-wise via indexing/len, not `==`, matching every other fixture's
# own convention for list contents.
def int_list_eq(a: list[int], b: list[int]) -> bool:
    if len(a) != len(b):
        return False
    i: int = 0
    while i < len(a):
        if a[i] != b[i]:
            return False
        i += 1
    return True


# ---- list of ints ----

def test_deepcopy_list_of_ints() -> None:
    original: list[int] = [1, 2, 3]
    copied: list[int] = deepcopy(original)
    assert int_list_eq(copied, [1, 2, 3])
    copied.append(4)
    assert int_list_eq(original, [1, 2, 3])
    assert int_list_eq(copied, [1, 2, 3, 4])


# ---- nested list of lists ----

def test_deepcopy_nested_lists() -> None:
    original: list[list[int]] = [[1, 2], [3, 4]]
    copied: list[list[int]] = deepcopy(original)
    assert int_list_eq(copied[0], [1, 2])
    assert int_list_eq(copied[1], [3, 4])

    # Mutating the copy's inner list must not affect the original's --
    # a shallow container-copy would still alias the inner lists.
    copied[0].append(99)
    assert int_list_eq(copied[0], [1, 2, 99])
    assert int_list_eq(original[0], [1, 2])


# ---- dict with list values ----

def test_deepcopy_dict_with_list_values() -> None:
    original: dict[str, list[int]] = {"a": [1, 2], "b": [3, 4]}
    copied: dict[str, list[int]] = deepcopy(original)
    assert int_list_eq(copied["a"], [1, 2])
    assert int_list_eq(copied["b"], [3, 4])

    copied["a"].append(100)
    assert int_list_eq(copied["a"], [1, 2, 100])
    assert int_list_eq(original["a"], [1, 2])


# ---- dataclass with a mutable list field ----

def test_deepcopy_dataclass_mutable_field() -> None:
    original: DcBasket = DcBasket("fruit", [1, 2, 3])
    copied: DcBasket = deepcopy(original)
    assert copied.label == "fruit"
    assert int_list_eq(copied.items, [1, 2, 3])

    copied.items.append(4)
    assert int_list_eq(copied.items, [1, 2, 3, 4])
    assert int_list_eq(original.items, [1, 2, 3])


# ---- nested dataclasses ----

def test_deepcopy_nested_dataclass() -> None:
    original: DcRecord = DcRecord(1, DcPoint(2, 3))
    copied: DcRecord = deepcopy(original)
    assert copied.value == 1
    assert copied.child.x == 2
    assert copied.child.y == 3

    copied.value = 42
    assert original.value == 1


def test_deepcopy_sets_and_tuples() -> None:
    a: set[int] = {1, 2}
    b: tuple[list[int], str] = ([1], "x")
    c: list[set[int]] = [{1}]
    d: frozenset[int] = frozenset([3])
    a2 = deepcopy(a)
    b2 = deepcopy(b)
    c2 = deepcopy(c)
    d2 = deepcopy(d)
    a.add(5)
    b[0].append(3)
    c[0].add(9)
    assert sorted(a2) == [1, 2] and b2 == ([1], "x") and sorted(c2[0]) == [1] and sorted(d2) == [3]


@dataclass
class Switches:
    on: list[bool]
    named: dict[str, list[bool]]


def test_deepcopy_of_bools() -> None:
    s = Switches([True, False], {"a": [True]})
    c = deepcopy(s)
    c.on[0] = False
    c.named["a"].append(False)
    assert s == Switches([True, False], {"a": [True]})
    assert c == Switches([False, False], {"a": [True, False]})
    assert deepcopy([[True], [False]]) == [[True], [False]]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_deepcopy_list_of_ints, test_deepcopy_list_of_ints.__name__)
    registry.add_test_method(test_deepcopy_nested_lists, test_deepcopy_nested_lists.__name__)
    registry.add_test_method(test_deepcopy_dict_with_list_values, test_deepcopy_dict_with_list_values.__name__)
    registry.add_test_method(test_deepcopy_dataclass_mutable_field, test_deepcopy_dataclass_mutable_field.__name__)
    registry.add_test_method(test_deepcopy_nested_dataclass, test_deepcopy_nested_dataclass.__name__)
    registry.add_test_method(test_deepcopy_sets_and_tuples, test_deepcopy_sets_and_tuples.__name__)
    registry.add_test_method(test_deepcopy_of_bools, test_deepcopy_of_bools.__name__)
