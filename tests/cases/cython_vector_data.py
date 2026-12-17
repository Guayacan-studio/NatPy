# natpy-test: kind=native-only expect=run
# summary: cython.libcpp.vector[T].data() -- the new raw-pointer accessor
#   added for known-gaps.md gap #8 -- and the minimal cython.pointer[T]
#   indexing (`ptr[i]`, read and write-through) it relies on. Not
#   CPython-importable (cython.* has no real-Python meaning), so this is
#   kind=native-only, same as cython_native.py. Also: a native container
#   parameter (a `const&` in C++) used through a non-const operation --
#   `.data()`, `push_back`, `begin`, `m[k]`, `find`, `cython.address`, a
#   vector field of a @value_type parameter -- works on the callee's own copy,
#   so the caller's container is unchanged (value-vs-reference.md §4a).
# exercises: 01-type-system/primitives.md, 04-compiler-internals/cpp-glue.md

from dataclasses import dataclass

import cython
from cython.libc.stdint import int32_t, uint8_t
from cython.libcpp import unordered_map, unordered_set, vector
from natpy import value_type


# ---- empty vector ----

def test_data_on_empty_vector() -> None:
    v: vector[cython.int] = vector[cython.int]()
    # An empty vector's data() pointer value is implementation-defined
    # (may be nullptr or some non-dereferenceable sentinel) -- just verify
    # calling .data() doesn't crash. Do not read through it.
    p: cython.pointer[cython.int] = v.data()
    _ = p


# ---- non-empty vector, several element types ----

def test_data_read_matches_subscript_int32() -> None:
    v: vector[int32_t] = vector[int32_t]()
    v.push_back(10)
    v.push_back(20)
    v.push_back(30)
    p: cython.pointer[int32_t] = v.data()
    assert p[0] == v[0]
    assert p[1] == v[1]
    assert p[2] == v[2]
    assert p[0] == 10
    assert p[1] == 20
    assert p[2] == 30


def test_data_read_matches_subscript_uint8() -> None:
    v: vector[uint8_t] = vector[uint8_t]()
    v.push_back(1)
    v.push_back(255)
    v.push_back(42)
    p: cython.pointer[uint8_t] = v.data()
    assert p[0] == v[0]
    assert p[1] == v[1]
    assert p[2] == v[2]
    assert p[0] == 1
    assert p[1] == 255
    assert p[2] == 42


def test_data_read_matches_subscript_float() -> None:
    v: vector[cython.float] = vector[cython.float]()
    v.push_back(1.5)
    v.push_back(2.5)
    v.push_back(3.5)
    p: cython.pointer[cython.float] = v.data()
    assert p[0] == v[0]
    assert p[1] == v[1]
    assert p[2] == v[2]


# ---- write-through the pointer, visible via the vector's own subscript ----

def test_data_write_through_pointer() -> None:
    v: vector[int32_t] = vector[int32_t]()
    v.push_back(1)
    v.push_back(2)
    v.push_back(3)
    p: cython.pointer[int32_t] = v.data()
    p[0] = 100
    p[2] = 300
    assert v[0] == 100
    assert v[1] == 2
    assert v[2] == 300


# ---- pointer arithmetic / indexing against several offsets, including the
#      last valid index ----

def test_data_pointer_arithmetic_offsets() -> None:
    v: vector[int32_t] = vector[int32_t]()
    v.push_back(0)
    v.push_back(11)
    v.push_back(22)
    v.push_back(33)
    v.push_back(44)
    p: cython.pointer[int32_t] = v.data()
    assert p[0] == 0
    assert p[2] == 22
    assert p[4] == 44  # last valid index
    q: cython.pointer[int32_t] = p + 4
    assert q[0] == 44
    r: cython.pointer[int32_t] = q - 4
    assert r[0] == 0
    diff: cython.size_t = q - p
    assert diff == 4


# ---- a container parameter: the callee's non-const uses touch its own copy ----

def param_data_sum(values: vector[int32_t]) -> int:
    p: cython.pointer[int32_t] = values.data()
    total: int = 0
    i: int = 0
    while i < int(values.size()):
        total += int(p[i])
        i += 1
    return total


def param_data_write(values: vector[int32_t]) -> int:
    p: cython.pointer[int32_t] = values.data()
    p[0] = 99
    return int(values[0])


def param_grow(values: vector[int32_t]) -> int:
    values.push_back(7)
    values.reserve(16)
    values.pop_back()
    values.push_back(8)
    it: cython.libcpp.vector_iterator[int32_t] = values.begin()
    _ = it
    return int(values.size())


def param_address(values: vector[int32_t]) -> int:
    p: cython.pointer[vector[int32_t]] = cython.address(values)
    _ = p
    return int(values.size())


def param_map_read(m: unordered_map[int32_t, int32_t], k: int32_t) -> int:
    # `m[k]` is C++ operator[], which inserts a missing key.
    return int(m[k])


def param_map_find(m: unordered_map[int32_t, int32_t], k: int32_t) -> int:
    it: cython.libcpp.unordered_map_iterator[int32_t, int32_t] = m.find(k)
    return int(it.second())


def param_set_read(s: unordered_set[int32_t]) -> int:
    it: cython.libcpp.unordered_set_iterator[int32_t] = s.begin()
    _ = it
    return int(s.count(3)) + int(s.size())


@value_type
@dataclass
class Samples:
    items: vector[int32_t]
    scale: int


def samples_first(b: Samples) -> int:
    b.items.push_back(5)
    p: cython.pointer[int32_t] = b.items.data()
    return int(p[0]) * b.scale


def test_container_parameters() -> None:
    v: vector[int32_t] = vector[int32_t]()
    v.push_back(1)
    v.push_back(2)
    v.push_back(3)
    assert param_data_sum(v) == 6
    assert param_data_write(v) == 99
    assert v[0] == 1
    assert param_grow(v) == 4
    assert param_address(v) == 3
    assert v.size() == 3
    m: unordered_map[int32_t, int32_t] = unordered_map[int32_t, int32_t]()
    m[1] = 10
    assert param_map_read(m, 1) == 10
    assert param_map_read(m, 2) == 0
    assert m.size() == 1
    assert param_map_find(m, 1) == 10
    s: unordered_set[int32_t] = unordered_set[int32_t]()
    s.insert(3)
    assert param_set_read(s) == 2
    b: Samples = Samples(v, 2)
    assert samples_first(b) == 2
    assert b.items.size() == 3


def __main__() -> int:
    test_data_on_empty_vector()
    test_data_read_matches_subscript_int32()
    test_data_read_matches_subscript_uint8()
    test_data_read_matches_subscript_float()
    test_data_write_through_pointer()
    test_data_pointer_arithmetic_offsets()
    test_container_parameters()
    return 0
