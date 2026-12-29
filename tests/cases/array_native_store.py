# natpy-test: kind=case expect=run
# summary: `a[i] = v` on array.array / bytearray is the native, non-virtual `setitem` -- every typecode's
#   range edges (exact OverflowError text), negative and out-of-range indices, 'f' rounding, bool and
#   SupportsIndex keys, augmented assignment, slice stores (still `__setitem__`), and stores through
#   MutableSequence[int] parameters (still the virtual dunder)
# exercises: runtime/python/natpy_stdlib/array.py, 02-runtime-library/collections.md §4a,
#   sema/checker.cpp's native index key for a store, codegen's emit_subscript_assign

from __future__ import annotations
from array import array
from typing import MutableSequence, SupportsIndex
from test_registry import ITestRegistry


class array_native_store__Idx(SupportsIndex):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __index__(self) -> int:
        return self.n


def array_native_store__store_msg(a: array[int], index: int, value: int) -> str:
    """The OverflowError text of `a[index] = value`, or "" when it is stored."""
    try:
        a[index] = value
    except OverflowError as e:
        return str(e)
    return ""


def array_native_store__check_edges(a: array[int], lo: int, hi: int, low_name: str, high_name: str) -> None:
    assert array_native_store__store_msg(a, 0, lo) == ""
    assert a[0] == lo
    assert array_native_store__store_msg(a, 1, hi) == ""
    assert a[1] == hi
    # The failed stores leave the elements untouched. CPython words the overflow of the wider
    # typecodes differently, so only `b`/`B`/`h`/`H` pin the text here (a name of "" skips it); the
    # rest is pinned by array_native_store_messages.py.
    low_msg: str = array_native_store__store_msg(a, 0, lo - 1)
    high_msg: str = array_native_store__store_msg(a, 1, hi + 1)
    assert low_msg != ""
    assert high_msg != ""
    if low_name != "":
        assert low_msg == low_name + " is less than minimum"
        assert high_msg == high_name + " is greater than maximum"
    assert a[0] == lo
    assert a[1] == hi


def test_range_edges_small_typecodes() -> None:
    array_native_store__check_edges(array("b", [0, 0]), -128, 127, "signed char", "signed char")
    array_native_store__check_edges(array("B", [0, 0]), 0, 255, "unsigned byte integer", "unsigned byte integer")
    array_native_store__check_edges(array("h", [0, 0]), -32768, 32767, "signed short integer", "signed short integer")
    array_native_store__check_edges(array("H", [0, 0]), 0, 65535, "unsigned short", "unsigned short")
    array_native_store__check_edges(array("i", [0, 0]), -2147483648, 2147483647, "", "")
    array_native_store__check_edges(array("I", [0, 0]), 0, 4294967295, "", "")


def test_range_edges_long_typecodes() -> None:
    # 'l'/'L' are sizeof(long): 4 bytes on Windows, 8 on LP64.
    la: array[int] = array("l")
    if la.itemsize == 4:
        array_native_store__check_edges(array("l", [0, 0]), -2147483648, 2147483647, "", "")
        array_native_store__check_edges(array("L", [0, 0]), 0, 4294967295, "", "")
    else:
        big: array[int] = array("l", [0])
        big[0] = 9223372036854775807
        assert big[0] == 9223372036854775807
        big[0] = -9223372036854775807 - 1
        assert big[0] == -9223372036854775807 - 1
        u: array[int] = array("L", [0])
        assert array_native_store__store_msg(u, 0, -1) != ""
        u[0] = 9223372036854775807
        assert u[0] == 9223372036854775807


def test_range_edges_eight_byte_typecodes() -> None:
    q: array[int] = array("q", [0])
    q[0] = 9223372036854775807
    assert q[0] == 9223372036854775807
    q[0] = -9223372036854775807 - 1
    assert q[0] == -9223372036854775807 - 1
    # 'Q' holds only the non-negative int64 range (an inherent NatPy deviation): -1 is the one error.
    u: array[int] = array("Q", [0])
    assert array_native_store__store_msg(u, 0, -1) != ""
    assert u[0] == 0
    u[0] = 9223372036854775807
    assert u[0] == 9223372036854775807


def test_negative_and_out_of_range_indices() -> None:
    a: array[int] = array("i", [1, 2, 3])
    a[-1] = 30
    a[-3] = 10
    a[1] = 20
    assert a.tolist() == [10, 20, 30]
    for bad in (3, -4, 100):
        raised: bool = False
        try:
            a[bad] = 7
        except IndexError as e:
            raised = True
            assert str(e) == "array assignment index out of range"
        assert raised
    assert a.tolist() == [10, 20, 30]
    empty: array[int] = array("b")
    raised2: bool = False
    try:
        empty[0] = 1
    except IndexError:
        raised2 = True
    assert raised2


def test_index_error_wins_over_range_error() -> None:
    a: array[int] = array("b", [0])
    raised: bool = False
    try:
        a[5] = 1000
    except IndexError:
        raised = True
    assert raised


def test_float_typecodes() -> None:
    f: array[float] = array("f", [0.0, 0.0])
    f[0] = 0.1
    # 'f' rounds to single precision, as in CPython.
    assert f[0] != 0.1
    assert abs(f[0] - 0.1) < 1e-7
    f[-1] = 1e40
    assert f[1] == float("inf")
    f[1] = 2.5
    assert f[1] == 2.5
    d: array[float] = array("d", [0.0])
    d[0] = 0.1
    assert d[0] == 0.1
    d[-1] = 1e300
    assert d[0] == 1e300


def test_bool_and_supportsindex_keys() -> None:
    a: array[int] = array("h", [0, 0, 0])
    a[True] = 5
    assert a.tolist() == [0, 5, 0]
    a[array_native_store__Idx(2)] = 9
    a[array_native_store__Idx(-3)] = 4
    assert a.tolist() == [4, 5, 9]
    raised: bool = False
    try:
        a[array_native_store__Idx(3)] = 1
    except IndexError:
        raised = True
    assert raised


def test_augmented_assignment() -> None:
    a: array[int] = array("b", [100, 1, 2])
    a[1] += 5
    a[-1] *= 10
    assert a.tolist() == [100, 6, 20]
    raised: bool = False
    try:
        a[0] += 100
    except OverflowError:
        raised = True
    assert raised
    assert a[0] == 100
    f: array[float] = array("d", [1.5])
    f[0] += 1.0
    f[0] *= 2.0
    assert f[0] == 5.0


def test_store_in_loop() -> None:
    a: array[int] = array("i", [0, 0, 0])
    i: int = 0
    while i < 3:
        a[i] = i * i
        i += 1
    assert a.tolist() == [0, 1, 4]


def test_slice_stores_unchanged() -> None:
    a: array[int] = array("i", [1, 2, 3, 4])
    a[1:3] = array("i", [9, 8, 7])
    assert a.tolist() == [1, 9, 8, 7, 4]
    s: slice = slice(0, 2)
    a[s] = array("i", [5])
    assert a.tolist() == [5, 8, 7, 4]
    raised: bool = False
    try:
        a[0:1] = array("h", [1])
    except TypeError:
        raised = True
    assert raised


def array_native_store__fill(seq: MutableSequence[int], value: int) -> None:
    seq[0] = value
    seq[-1] = value + 1


def test_store_through_mutable_sequence() -> None:
    a: array[int] = array("b", [0, 0, 0])
    array_native_store__fill(a, 10)
    assert a.tolist() == [10, 0, 11]
    raised: bool = False
    try:
        array_native_store__fill(a, 127)
    except OverflowError as e:
        raised = True
        assert str(e) == "signed char is greater than maximum"
    assert raised
    raised = False
    seq: MutableSequence[int] = a
    try:
        seq[3] = 1
    except IndexError as e:
        raised = True
        assert str(e) == "array assignment index out of range"
    assert raised
    ba: bytearray = bytearray(b"abc")
    array_native_store__fill(ba, 65)
    assert ba[0] == 65 and ba[1] == 98 and ba[2] == 66


def test_bytearray_native_store() -> None:
    ba: bytearray = bytearray(b"abc")
    ba[0] = 255
    ba[-1] = 7
    ba[True] = 1
    ba[array_native_store__Idx(2)] = 9
    assert ba[0] == 255 and ba[1] == 1 and ba[2] == 9
    ba[1] += 4
    assert ba[1] == 5
    for bad in (256, -1, 1000):
        raised: bool = False
        try:
            ba[0] = bad
        except ValueError as e:
            raised = True
            assert str(e) == "byte must be in range(0, 256)"
        assert raised
    assert ba[0] == 255
    raised2: bool = False
    try:
        ba[3] = 1
    except IndexError as e:
        raised2 = True
        assert str(e) == "bytearray index out of range"
    assert raised2
    ba[0:2] = b"xy"
    assert ba[0] == 120 and ba[1] == 121


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_range_edges_small_typecodes, test_range_edges_small_typecodes.__name__)
    registry.add_test_method(test_range_edges_long_typecodes, test_range_edges_long_typecodes.__name__)
    registry.add_test_method(test_range_edges_eight_byte_typecodes, test_range_edges_eight_byte_typecodes.__name__)
    registry.add_test_method(test_negative_and_out_of_range_indices, test_negative_and_out_of_range_indices.__name__)
    registry.add_test_method(test_index_error_wins_over_range_error, test_index_error_wins_over_range_error.__name__)
    registry.add_test_method(test_float_typecodes, test_float_typecodes.__name__)
    registry.add_test_method(test_bool_and_supportsindex_keys, test_bool_and_supportsindex_keys.__name__)
    registry.add_test_method(test_augmented_assignment, test_augmented_assignment.__name__)
    registry.add_test_method(test_store_in_loop, test_store_in_loop.__name__)
    registry.add_test_method(test_slice_stores_unchanged, test_slice_stores_unchanged.__name__)
    registry.add_test_method(test_store_through_mutable_sequence, test_store_through_mutable_sequence.__name__)
    registry.add_test_method(test_bytearray_native_store, test_bytearray_native_store.__name__)
