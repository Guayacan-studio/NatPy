# natpy-test: kind=native-only expect=run
# summary: cython.* native-interop surface (primitive types, fixed-width
#   stdint types, native functions, pointer arithmetic, cython.cast between
#   integers and pointers (writing through a pointer to a bytearray/array/list
#   buffer_info() address), and the
#   libcpp vector/unordered_map/unordered_set wrappers), gathered into one
#   file and self-checked via assert/exit code -- `cython.*` is not
#   importable under CPython, so none of this can be a `kind=case`
#   differential fixture against the oracle.
# exercises: 01-type-system/primitives.md
from __future__ import annotations

import math
from array import array

import cython
from cython.libc.stdint import (
    int8_t,
    int16_t,
    int32_t,
    int64_t,
    uint8_t,
    uint16_t,
    uint32_t,
    uint64_t,
)
from cython.libcpp import (
    unordered_map,
    unordered_map_iterator,
    unordered_set,
    unordered_set_iterator,
    vector,
    vector_iterator,
)
from cython import int as cy_int


# ---- stdint ----

def test_cython_stdint() -> None:
    a: int8_t = 1
    b: int16_t = 2
    c: int32_t = 3
    d: int64_t = 4
    e: uint8_t = 5
    f: uint16_t = 6
    g: uint32_t = 7
    h: uint64_t = 8
    assert a == 1
    assert b == 2
    assert c == 3
    assert d == 4
    assert e == 5
    assert f == 6
    assert g == 7
    assert h == 8


# ---- native_functions ----

def test_cython_native_functions() -> None:
    x: cython.double = 3.7
    i: cython.int = cython.cast(cython.int, x)
    assert i == 3
    truthy: cython.bint = cython.likely(i > 0)
    assert truthy
    falsy: cython.bint = cython.unlikely(i < 0)
    assert not falsy
    p: cython.pointer[cython.double] = cython.address(x)
    _ = p
    sz: cython.size_t = cython.sizeof(cython.int)
    assert sz == 4
    # As the whole test of an `if`/`elif` the hint becomes a C++20 [[likely]]/[[unlikely]] branch attribute.
    taken: int = 0
    if cython.unlikely(i < 0):
        taken = 1
    elif cython.likely(i == 3):
        taken = 2
    assert taken == 2
    # The `cython.float` overload of an @__inline__ stdlib math function is <cmath>'s: NaN, no domain check.
    f: cython.float = 6.25
    r: cython.float = math.sqrt(f)
    assert r == 2.5
    assert math.isnan(math.sqrt(cython.cast(cython.float, -1.0)))


# ---- pointer ----

def test_cython_pointer() -> None:
    val: cython.int = 42
    ptr: cython.pointer[cython.int] = cython.address(val)
    ptr2: cython.pointer[cython.int] = ptr + 2
    ptr3: cython.pointer[cython.int] = ptr2 - 1
    diff: cython.size_t = ptr2 - ptr
    assert diff == 2
    diff2: cython.size_t = ptr3 - ptr
    assert diff2 == 1


def test_cython_pointer_integer_casts() -> None:
    raw = bytearray(b"abcd")
    addr, n = raw.buffer_info()
    assert n == 4
    p: cython.pointer[uint8_t] = cython.cast(cython.pointer[uint8_t], addr)
    p[1] = 90
    assert raw == bytearray(b"aZcd")
    back: int = cython.cast(int, p)
    assert back == addr
    width: uint64_t = cython.cast(uint64_t, p)
    assert int(width) == addr
    floats = array("f", [1.0, 2.0])
    fp: cython.pointer[cython.float] = cython.cast(cython.pointer[cython.float], floats.buffer_info()[0])
    fp[1] = 7.5
    assert floats[1] == 7.5
    as_bytes: cython.pointer[uint8_t] = cython.cast(cython.pointer[uint8_t], fp)
    assert cython.cast(int, as_bytes) == floats.buffer_info()[0]
    counts: list[int] = [1, 2, 3]
    ip: cython.pointer[cython.longlong] = cython.cast(cython.pointer[cython.longlong], counts.buffer_info()[0])
    ip[2] = 30
    assert counts == [1, 2, 30]


# ---- primitives ----

def test_cython_primitives() -> None:
    a: cython.short = 1
    b: cython.int = 5
    c: cython.float = 3.14
    d: cython.double = 2.71
    e: cython.long = 100
    f: cython.longlong = 1000
    g: cython.ulong = 50
    h: cython.ulonglong = 500
    i: cython.char = 65
    j: cython.size_t = 0
    k: cython.bint = True
    assert a == 1
    assert b == 5
    assert c > 3.13 and c < 3.15
    assert d > 2.70 and d < 2.72
    assert e == 100
    assert f == 1000
    assert g == 50
    assert h == 500
    assert i == 65
    assert j == 0
    assert k


# ---- unordered_map ----

def test_cython_unordered_map() -> None:
    m: unordered_map[cython.int, cython.float] = unordered_map[cython.int, cython.float]()
    m[1] = 3.14
    m.insert(2, 1.5)
    assert m.size() == 2
    v: cython.float = m[1]
    assert v > 3.13 and v < 3.15
    v2: cython.float = m[2]
    assert v2 > 1.49 and v2 < 1.51
    k: cython.int = 1
    found: unordered_map_iterator[cython.int, cython.float] = m.find(k)
    end: unordered_map_iterator[cython.int, cython.float] = m.end()
    assert found != end
    assert found.first() == 1
    key: cython.int = found.first()
    val: cython.float = found.second()
    assert key == 1
    assert val > 3.13 and val < 3.15


# ---- unordered_set ----

def test_cython_unordered_set() -> None:
    s: unordered_set[cython.int] = unordered_set[cython.int]()
    s.insert(10)
    s.insert(20)
    assert s.size() == 2
    assert s.count(10) == 1
    assert s.count(30) == 0
    s.erase(10)
    assert s.count(10) == 0
    assert s.size() == 1
    it: unordered_set_iterator[cython.int] = s.begin()
    end: unordered_set_iterator[cython.int] = s.end()
    assert it != end
    s.clear()
    assert s.size() == 0
    assert s.begin() == s.end()


# ---- vector ----

def test_cython_vector() -> None:
    v: vector[cython.int] = vector[cython.int]()
    v.push_back(10)
    v.push_back(20)
    v2: vector[cy_int] = vector[cython.int]()
    v2.push_back(20)
    assert v2[0] == 20
    assert v.size() == 2
    assert v[0] == 10
    v[1] = 30
    assert v[1] == 30
    cap: cython.size_t = v.capacity()
    assert cap >= 2
    v.reserve(100)
    assert v.capacity() >= 100
    it: vector_iterator[cython.int] = v.begin()
    it2: vector_iterator[cython.int] = v.end()
    it3: vector_iterator[cython.int] = it + 1
    assert it != it2
    assert it3 != it
    v.clear()
    assert v.size() == 0


def __main__() -> int:
    test_cython_stdint()
    test_cython_native_functions()
    test_cython_pointer()
    test_cython_pointer_integer_casts()
    test_cython_primitives()
    test_cython_unordered_map()
    test_cython_unordered_set()
    test_cython_vector()
    return 0
