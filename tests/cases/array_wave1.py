# natpy-test: kind=case expect=run
# summary: array.array-style packed numeric buffers -- one uniform array[T]
#   class over the full b/B/h/H/i/I/l/L/q/Q/f/d typecode table
# exercises: runtime/python/natpy_stdlib/array.py (redo of the earlier
#   array_f/array_i two-class design), the compiler's literal-typecode
#   dispatch (sema/checker.cpp's `array(...)` handling)

from __future__ import annotations
from array import array
from test_registry import ITestRegistry


def test_construct_from_iterable_int() -> None:
    a: array[int] = array('b', [1, 2, 3])
    assert len(a) == 3
    assert a[0] == 1
    assert a[1] == 2
    assert a[2] == 3
    assert a.typecode == "b"
    assert a.itemsize == 1


def test_construct_from_iterable_float() -> None:
    a: array[float] = array('f', [1.5, 2.5, 3.5])
    assert len(a) == 3
    total: float = 0.0
    for v in a:
        total += v
    assert total == 7.5
    assert a.typecode == "f"
    assert a.itemsize == 4


def test_construct_empty() -> None:
    a: array[int] = array('i')
    assert len(a) == 0
    a.append(42)
    assert len(a) == 1
    assert a[0] == 42


def test_typecode_spread_construct_and_index() -> None:
    ab: array[int] = array('b', [-128, 0, 127])
    aB: array[int] = array('B', [0, 128, 255])
    ai: array[int] = array('i', [-2147483648, 0, 2147483647])
    aI: array[int] = array('I', [0, 2147483648, 4294967295])
    aq: array[int] = array('q', [-9223372036854775807 - 1, 0, 9223372036854775807])
    af: array[float] = array('f', [1.0, -2.5, 3.25])

    assert ab[0] == -128 and ab[2] == 127
    assert aB[1] == 128 and aB[2] == 255
    assert ai[0] == -2147483648 and ai[2] == 2147483647
    assert aI[1] == 2147483648 and aI[2] == 4294967295
    assert aq[0] == -9223372036854775807 - 1 and aq[2] == 9223372036854775807
    assert af[1] == -2.5


def test_append_extend_index_assignment() -> None:
    a: array[int] = array('i')
    a.append(10)
    a.append(20)
    a.extend([30, 40])
    assert len(a) == 4
    assert a[0] == 10
    assert a[-1] == 40
    a[1] = 99
    assert a[1] == 99
    assert a[-1] == 40


def test_contains_index_count() -> None:
    a: array[int] = array('h', [1, 2, 3, 2, 1])
    assert 2 in a
    assert 99 not in a
    assert a.index(2) == 1
    assert a.count(1) == 2


def test_reversed_and_tolist() -> None:
    a: array[int] = array('i', [1, 2, 3])
    rev: list[int] = list(reversed(a))
    assert rev == [3, 2, 1]
    assert a.tolist() == [1, 2, 3]


def test_fromlist() -> None:
    a: array[int] = array('i', [1, 2])
    a.fromlist([3, 4])
    assert a.tolist() == [1, 2, 3, 4]


def test_tobytes_frombytes_roundtrip_int() -> None:
    a: array[int] = array('i', [7, -8, 123456])
    raw: bytes = a.tobytes()
    assert len(raw) == 12
    b: array[int] = array('i')
    b.frombytes(raw)
    assert len(b) == 3
    assert b[0] == 7
    assert b[1] == -8
    assert b[2] == 123456


def test_tobytes_frombytes_roundtrip_float() -> None:
    a: array[float] = array('d', [1.0, -2.5, 3.25])
    raw: bytes = a.tobytes()
    assert len(raw) == 24
    b: array[float] = array('d')
    b.frombytes(raw)
    assert len(b) == 3
    assert b[0] == 1.0
    assert b[1] == -2.5
    assert b[2] == 3.25


def test_construct_from_bytes() -> None:
    src: array[int] = array('i', [1, 2, 3])
    raw: bytes = src.tobytes()
    a: array[int] = array('i', raw)
    assert len(a) == 3
    assert a[0] == 1
    assert a[1] == 2
    assert a[2] == 3


def test_construct_from_bytearray() -> None:
    src: array[int] = array('B', [10, 20, 30])
    raw: bytes = src.tobytes()
    buf: bytearray = bytearray()
    n: int = len(raw)
    i: int = 0
    while i < n:
        buf.append(raw[i])
        i += 1
    a: array[int] = array('B', buf)
    assert len(a) == 3
    assert a[0] == 10
    assert a[1] == 20
    assert a[2] == 30


def test_overflow_signed_byte() -> None:
    a: array[int] = array('b')
    raised: bool = False
    try:
        a.append(128)
    except OverflowError:
        raised = True
    assert raised
    raised = False
    try:
        a.append(-129)
    except OverflowError:
        raised = True
    assert raised


def test_overflow_unsigned_byte() -> None:
    a: array[int] = array('B')
    raised: bool = False
    try:
        a.append(256)
    except OverflowError:
        raised = True
    assert raised
    raised = False
    try:
        a.append(-1)
    except OverflowError:
        raised = True
    assert raised


def test_overflow_setitem() -> None:
    a: array[int] = array('h', [0, 0])
    raised: bool = False
    try:
        a[0] = 40000
    except OverflowError:
        raised = True
    assert raised


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_construct_from_iterable_int, test_construct_from_iterable_int.__name__)
    registry.add_test_method(test_construct_from_iterable_float, test_construct_from_iterable_float.__name__)
    registry.add_test_method(test_construct_empty, test_construct_empty.__name__)
    registry.add_test_method(test_typecode_spread_construct_and_index, test_typecode_spread_construct_and_index.__name__)
    registry.add_test_method(test_append_extend_index_assignment, test_append_extend_index_assignment.__name__)
    registry.add_test_method(test_contains_index_count, test_contains_index_count.__name__)
    registry.add_test_method(test_reversed_and_tolist, test_reversed_and_tolist.__name__)
    registry.add_test_method(test_fromlist, test_fromlist.__name__)
    registry.add_test_method(test_tobytes_frombytes_roundtrip_int, test_tobytes_frombytes_roundtrip_int.__name__)
    registry.add_test_method(test_tobytes_frombytes_roundtrip_float, test_tobytes_frombytes_roundtrip_float.__name__)
    registry.add_test_method(test_construct_from_bytes, test_construct_from_bytes.__name__)
    registry.add_test_method(test_construct_from_bytearray, test_construct_from_bytearray.__name__)
    registry.add_test_method(test_overflow_signed_byte, test_overflow_signed_byte.__name__)
    registry.add_test_method(test_overflow_unsigned_byte, test_overflow_unsigned_byte.__name__)
    registry.add_test_method(test_overflow_setitem, test_overflow_setitem.__name__)
