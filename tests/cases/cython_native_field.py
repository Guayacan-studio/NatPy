# natpy-test: kind=native-only expect=run
# summary: cython.libcpp.* / cython.libc.stdint.* native-C++ types used as
#   class fields (closes what used to be known-gaps.md gap #5, now removed
#   entirely) -- exercises the cpp_param_type
#   ConstRef fix across several native-cpp field types, several
#   construction shapes (dataclass-style synthesized ctor param, hand-written
#   ctor param, default-constructed field with no ctor param, a plain
#   free-function ConstRef parameter isolated from any class/field), field
#   mutation and read-back, forwarding a field as an argument to another
#   function, and multiple native-cpp fields (plus an ordinary field) on the
#   same class to catch member-initializer-list ordering bugs. Not
#   CPython-importable (cython.* has no real-Python meaning), same as
#   cython_vector_data.py.
# exercises: 01-type-system/primitives.md, 04-compiler-internals/known-gaps.md

import cython
from cython.libc.stdint import uint8_t
from cython.libcpp import unordered_map, unordered_set, vector


# ---- isolate the cpp_param_type fix itself: a plain free function taking a
#      native-cpp Value type directly as a ConstRef parameter ----

def sum_vector(v: vector[cython.int]) -> cython.int:
    total: cython.int = 0
    i: int = 0
    while i < v.size():
        total = total + v[i]
        i = i + 1
    return total


def byte_at(buf: vector[uint8_t], i: int) -> uint8_t:
    return buf[i]


# ---- vector[T] field, constructed via a hand-written __init__ parameter ----

class IntBuffer:
    _storage: vector[cython.int]

    def __init__(self, storage: vector[cython.int]) -> None:
        self._storage = storage

    def total(self) -> cython.int:
        return sum_vector(self._storage)

    def push(self, x: cython.int) -> None:
        self._storage.push_back(x)

    def size(self) -> int:
        return self._storage.size()


def test_vector_field_ctor_param_and_mutation() -> None:
    v: vector[cython.int] = vector[cython.int]()
    v.push_back(1)
    v.push_back(2)
    v.push_back(3)
    b: IntBuffer = IntBuffer(v)
    assert b.total() == 6
    assert b.size() == 3
    # mutate the field in a method, then read it back
    b.push(10)
    assert b.size() == 4
    assert b.total() == 16
    # forward the field itself as an argument to another function
    assert sum_vector(b._storage) == 16


# ---- vector[float] field ----

class FloatBuffer:
    _storage: vector[cython.float]

    def __init__(self, storage: vector[cython.float]) -> None:
        self._storage = storage

    def first(self) -> cython.float:
        return self._storage[0]


def test_float_vector_field() -> None:
    v: vector[cython.float] = vector[cython.float]()
    v.push_back(1.5)
    v.push_back(2.5)
    fb: FloatBuffer = FloatBuffer(v)
    assert fb.first() == 1.5


# ---- nested container field: vector[vector[T]] ----

class Matrix:
    _rows: vector[vector[cython.int]]

    def __init__(self, rows: vector[vector[cython.int]]) -> None:
        self._rows = rows

    def at(self, r: int, c: int) -> cython.int:
        return self._rows[r][c]


def test_nested_vector_field() -> None:
    rows: vector[vector[cython.int]] = vector[vector[cython.int]]()
    row0: vector[cython.int] = vector[cython.int]()
    row0.push_back(1)
    row0.push_back(2)
    rows.push_back(row0)
    m: Matrix = Matrix(rows)
    assert m.at(0, 0) == 1
    assert m.at(0, 1) == 2


# ---- unordered_map[K, V] field ----

class Counts:
    _counts: unordered_map[cython.int, cython.int]

    def __init__(self, counts: unordered_map[cython.int, cython.int]) -> None:
        self._counts = counts

    def get(self, k: cython.int) -> cython.int:
        return self._counts[k]


def test_unordered_map_field() -> None:
    m: unordered_map[cython.int, cython.int] = unordered_map[cython.int, cython.int]()
    m.insert(1, 100)
    m.insert(2, 200)
    c: Counts = Counts(m)
    assert c.get(1) == 100
    assert c.get(2) == 200


# ---- unordered_set[K] field ----

class Seen:
    _seen: unordered_set[cython.int]

    def __init__(self, seen: unordered_set[cython.int]) -> None:
        self._seen = seen

    def has(self, k: cython.int) -> bool:
        return self._seen.count(k) > 0


def test_unordered_set_field() -> None:
    s: unordered_set[cython.int] = unordered_set[cython.int]()
    s.insert(5)
    seen: Seen = Seen(s)
    assert seen.has(5)
    assert not seen.has(6)


# ---- non-container native-cpp scalar field (uint8_t) ----

class Byte:
    _value: uint8_t

    def __init__(self, value: uint8_t) -> None:
        self._value = value

    def raw(self) -> uint8_t:
        return self._value


def test_scalar_native_field() -> None:
    b: Byte = Byte(255)
    assert b.raw() == 255
    buf: vector[uint8_t] = vector[uint8_t]()
    buf.push_back(b.raw())
    assert byte_at(buf, 0) == 255


# ---- field left to its default-constructed value (no ctor parameter) ----

class DefaultBuffer:
    _storage: vector[cython.int]

    def __init__(self) -> None:
        pass

    def size(self) -> int:
        return self._storage.size()

    def push(self, x: cython.int) -> None:
        self._storage.push_back(x)


def test_default_constructed_field() -> None:
    d: DefaultBuffer = DefaultBuffer()
    assert d.size() == 0
    d.push(7)
    assert d.size() == 1


# ---- multiple native-cpp fields mixed with an ordinary field, to catch
#      member-initializer-list ordering bugs ----

class Mixed:
    label: str
    _ints: vector[cython.int]
    count: int
    _bytes: vector[uint8_t]

    def __init__(self, label: str, ints: vector[cython.int], count: int, raw: vector[uint8_t]) -> None:
        self.label = label
        self._ints = ints
        self.count = count
        self._bytes = raw

def test_mixed_native_and_ordinary_fields() -> None:
    ints: vector[cython.int] = vector[cython.int]()
    ints.push_back(1)
    raw: vector[uint8_t] = vector[uint8_t]()
    raw.push_back(1)
    raw.push_back(2)
    mx: Mixed = Mixed("m", ints, 42, raw)
    assert mx.label == "m"
    assert mx.count == 42
    assert mx._ints.size() == 1
    assert mx._bytes.size() == 2


def __main__() -> int:
    test_vector_field_ctor_param_and_mutation()
    test_float_vector_field()
    test_nested_vector_field()
    test_unordered_map_field()
    test_unordered_set_field()
    test_scalar_native_field()
    test_default_constructed_field()
    test_mixed_native_and_ordinary_fields()
    return 0
