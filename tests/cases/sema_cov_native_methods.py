# natpy-test: kind=native-only expect=run
# summary: every method of the cython.libcpp containers and iterators, called by name too, and numbers converted to native elements
from __future__ import annotations

from enum import IntEnum

import cython
from cython.libc.stdint import uint8_t
from cython.libcpp import (
    unordered_map,
    unordered_map_iterator,
    unordered_set,
    unordered_set_iterator,
    vector,
    vector_iterator,
)


def test_vector_methods() -> None:
    v: vector[int] = vector[int]()
    v.reserve(4)
    assert v.capacity() >= 4
    v.push_back(5)
    v.push_back(6)
    v.push_back(7)
    v.pop_back()
    assert v.size() == 2
    v.__setitem__(0, 8)
    assert v.__getitem__(0) + v[1] == 14
    p: cython.pointer[int] = v.data()
    assert p[1] == 6
    first: vector_iterator[int] = v.begin()
    second = first + 1
    assert second.__add__(1) == v.end()
    v.clear()
    assert v.size() == 0


def test_map_methods() -> None:
    m: unordered_map[int, int] = unordered_map[int, int]()
    m.insert(1, 2)
    m.__setitem__(3, 4)
    m[5] = 6
    assert m.size() == 3
    assert m.__getitem__(1) + m[3] == 6
    found: unordered_map_iterator[int, int] = m.find(5)
    assert (found.first(), found.second()) == (5, 6)
    m.erase(1)
    assert m.size() == 2 and m.find(1) == m.end() and not (m.begin() == m.end())
    m.clear()
    assert m.begin() == m.end()


def test_set_methods() -> None:
    s: unordered_set[int] = unordered_set[int]()
    s.insert(1)
    s.insert(2)
    assert s.size() == 2 and s.count(1) == 1
    s.erase(1)
    assert s.count(1) == 0
    start: unordered_set_iterator[int] = s.begin()
    assert not (start == s.end())
    s.clear()
    assert s.size() == 0


def displays(a: cython.int, b: float, c: uint8_t) -> str:
    floats: list[float] = [1, a, b, c, True]
    ints: list[int] = [a, c, 1]
    doubles: list[cython.double] = [1, b, 2.5, a]
    small: list[uint8_t] = [1, 2, c]
    by_float: dict[int, float] = {a: a}
    pair: tuple[float, int] = (a, c)
    return f"{floats} {ints} {len(doubles)} {len(small)} {by_float[1]} {pair}"


def test_numbers_in_displays() -> None:
    assert displays(1, 2.5, 3) == "[1.0, 1.0, 2.5, 3.0, 1.0] [1, 3, 1] 4 3 1.0 (1.0, 3)"


def raw(p: cython.pointer) -> bool:
    return p is None


class Slot(IntEnum):
    FIRST = 0
    SECOND = 1


def last_of(v: vector[int]) -> int:
    return v.back() if not v.empty() else -1


def test_more_vector_methods() -> None:
    v: vector[int] = vector[int]()
    assert v.empty() and last_of(v) == -1
    v.resize(2)
    v.resize(3, 7)
    assert v.front() == 0 and last_of(v) == 7 and v.at(2) == 7 and v[Slot.SECOND] == 0
    v.insert(v.begin(), 5)
    v.erase(v.begin() + 1)
    assert v.size() == 3 and v[Slot.FIRST] == 5
    v.erase(v.begin(), v.begin() + 2)
    v.shrink_to_fit()
    other: vector[int] = vector[int]()
    other.swap(v)
    assert v.empty() and other.size() == 1


def test_more_hash_methods() -> None:
    m: unordered_map[int, int] = unordered_map[int, int]()
    m.reserve(4)
    m[1] = 2
    assert m.count(1) == 1 and m.contains(1) and not m.contains(2) and m.at(1) == 2 and not m.empty()
    s: unordered_set[int] = unordered_set[int]()
    s.reserve(4)
    s.insert(3)
    assert s.contains(3) and not s.empty() and not (s.find(3) == s.end())
    t: unordered_set[int] = unordered_set[int]()
    t.swap(s)
    assert s.empty() and t.size() == 1


def test_cast_with_typecheck() -> None:
    n: cython.int = 3
    assert cython.cast(cython.double, n, typecheck=True) == 3.0


def test_pointer_truth() -> None:
    n: cython.int = 3
    p = cython.address(n)
    empty = cython.cast(cython.pointer[cython.int], 0)
    assert bool(p) and not bool(empty)
    assert (empty or p) == p and (empty and p) == empty


def item_at[N: (uint8_t, int)](xs: list[int], n: N) -> int:
    return xs[n]


def test_native_index_of_a_type_parameter() -> None:
    n: uint8_t = 1
    assert item_at([4, 5], n) == 5 and item_at([4, 5], 0) == 4


def __main__() -> int:
    test_native_index_of_a_type_parameter()
    test_vector_methods()
    test_map_methods()
    test_set_methods()
    test_numbers_in_displays()
    test_pointer_truth()
    test_more_vector_methods()
    test_more_hash_methods()
    test_cast_with_typecheck()
    return 0
