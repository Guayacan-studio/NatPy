# natpy-test: kind=case expect=run
# summary: array.array beyond construction -- identity-resolved constructor
#   (aliases, module attribute form), typed initializer with literal
#   retargeting, slices returning arrays, slice assignment/deletion, the
#   MutableSequence surface (insert/pop/remove/reverse/clear), byteswap,
#   buffer_info, arithmetic and ordering dunders, repr, bool, per-typecode
#   itemsize including 'l', runtime typecode mismatches, and use through
#   Sequence/MutableSequence/Iterable parameters
# exercises: runtime/python/natpy_stdlib/array.py, sema/checker.cpp's
#   stdlib-intrinsic identity resolution (type_of_stdlib_intrinsic)

from __future__ import annotations
import array as arrmod
from array import array
from array import array as A
from typing import Iterable, MutableSequence, Sequence
from test_registry import ITestRegistry


def total_of(items: Iterable[int]) -> int:
    total: int = 0
    for v in items:
        total += v
    return total


def first_of(items: Sequence[int]) -> int:
    return items[0]


def bump(items: MutableSequence[int]) -> None:
    items.append(99)
    items[0] = 7


def test_identity_forms() -> None:
    a: array[int] = A('i', [1, 2, 3])
    b: arrmod.array[int] = arrmod.array('h', [4, 5])
    assert a.typecode == "i" and a.itemsize == 4
    assert b.typecode == "h" and b.itemsize == 2
    assert a[1] == 2 and b[1] == 5
    c = arrmod.array('d')
    c.append(1.5)
    assert c[0] == 1.5


def test_float_initializer_retargeting() -> None:
    a: array[float] = array('d', [1, 2, 3])
    assert a[0] == 1.0 and a[2] == 3.0
    assert a.tolist() == [1.0, 2.0, 3.0]
    e: array[float] = array('f', [])
    assert len(e) == 0


def test_itemsize_table() -> None:
    assert array('b').itemsize == 1
    assert array('B').itemsize == 1
    assert array('h').itemsize == 2
    assert array('H').itemsize == 2
    assert array('i').itemsize == 4
    assert array('I').itemsize == 4
    assert array('l').itemsize in (4, 8)
    assert array('L').itemsize == array('l').itemsize
    assert array('q').itemsize == 8
    assert array('Q').itemsize == 8
    assert array('f').itemsize == 4
    assert array('d').itemsize == 8


def test_long_values_full_width() -> None:
    a: array[int] = array('q', [2147483648, -3000000000])
    assert a[0] == 2147483648 and a[1] == -3000000000
    assert len(a.tobytes()) == 16
    b: array[int] = array('l', [2147483647, -2147483648])
    assert b[0] == 2147483647 and b[1] == -2147483648
    assert len(b.tobytes()) == 2 * b.itemsize


def test_slicing() -> None:
    a: array[int] = array('i', [10, 20, 30, 40, 50])
    s = a[1:4]
    assert s.tolist() == [20, 30, 40]
    assert s.typecode == "i"
    assert a[::2].tolist() == [10, 30, 50]
    assert a[::-1].tolist() == [50, 40, 30, 20, 10]
    assert a[-2:].tolist() == [40, 50]
    assert len(a[3:1]) == 0
    s.append(1)
    assert len(a) == 5


def test_negative_index_and_errors() -> None:
    a: array[int] = array('h', [1, 2, 3])
    assert a[-1] == 3 and a[-3] == 1
    raised: bool = False
    try:
        a[3]
    except IndexError:
        raised = True
    assert raised
    raised = False
    try:
        a[-4] = 0
    except IndexError:
        raised = True
    assert raised


def test_slice_assignment() -> None:
    a: array[int] = array('i', [1, 2, 3, 4, 5])
    a[1:3] = array('i', [9, 9, 9, 9])
    assert a.tolist() == [1, 9, 9, 9, 9, 4, 5]
    a[::2] = array('i', [0, 0, 0, 0])
    assert a.tolist() == [0, 9, 0, 9, 0, 4, 0]
    a[:] = a
    assert a.tolist() == [0, 9, 0, 9, 0, 4, 0]
    raised: bool = False
    try:
        a[::2] = array('i', [1])
    except ValueError:
        raised = True
    assert raised
    raised = False
    try:
        a[0:1] = array('h', [1])
    except TypeError:
        raised = True
    assert raised


def test_delete() -> None:
    a: array[int] = array('B', [0, 1, 2, 3, 4, 5, 6])
    del a[0]
    assert a.tolist() == [1, 2, 3, 4, 5, 6]
    del a[-1]
    assert a.tolist() == [1, 2, 3, 4, 5]
    del a[1:3]
    assert a.tolist() == [1, 4, 5]
    b: array[int] = array('B', [0, 1, 2, 3, 4, 5])
    del b[::2]
    assert b.tolist() == [1, 3, 5]
    raised: bool = False
    try:
        del b[3]
    except IndexError:
        raised = True
    assert raised


def test_insert_pop_remove_reverse_clear() -> None:
    a: array[int] = array('i', [1, 2, 3])
    a.insert(1, 10)
    a.insert(-1, 20)
    a.insert(100, 30)
    a.insert(-100, 40)
    assert a.tolist() == [40, 1, 10, 2, 20, 3, 30]
    assert a.pop() == 30
    assert a.pop(0) == 40
    assert a.pop(-2) == 20
    assert a.tolist() == [1, 10, 2, 3]
    a.remove(10)
    assert a.tolist() == [1, 2, 3]
    raised: bool = False
    try:
        a.remove(77)
    except ValueError:
        raised = True
    assert raised
    a.reverse()
    assert a.tolist() == [3, 2, 1]
    raised = False
    try:
        a.pop(9)
    except IndexError:
        raised = True
    assert raised
    a.clear()
    assert len(a) == 0
    raised = False
    try:
        a.pop()
    except IndexError:
        raised = True
    assert raised


def test_insert_overflow() -> None:
    a: array[int] = array('b', [1])
    raised: bool = False
    try:
        a.insert(0, 128)
    except OverflowError:
        raised = True
    assert raised
    assert a.tolist() == [1]


def test_byteswap_and_buffer_info() -> None:
    a: array[int] = array('H', [0x0102, 0x0304])
    a.byteswap()
    assert a[0] == 0x0201 and a[1] == 0x0403
    a.byteswap()
    assert a[0] == 0x0102
    info = a.buffer_info()
    assert info[1] == 2
    assert info[0] != 0


def test_arithmetic() -> None:
    a: array[int] = array('i', [1, 2])
    b: array[int] = array('i', [3])
    c = a + b
    assert c.tolist() == [1, 2, 3]
    assert (a * 3).tolist() == [1, 2, 1, 2, 1, 2]
    assert (2 * b).tolist() == [3, 3]
    assert len(a * 0) == 0
    a += b
    assert a.tolist() == [1, 2, 3]
    a *= 2
    assert a.tolist() == [1, 2, 3, 1, 2, 3]
    a *= 0
    assert len(a) == 0
    raised: bool = False
    try:
        d = b + array('h', [1])
    except TypeError:
        raised = True
    assert raised


def test_comparison() -> None:
    a: array[int] = array('i', [1, 2, 3])
    b: array[int] = array('i', [1, 2, 3])
    assert a == b
    assert not (a != b)
    assert a == array('l', [1, 2, 3])
    assert a != array('i', [1, 2])
    assert array('i', [1, 2]) < a
    assert a <= b and a >= b
    assert array('i', [1, 3]) > a
    assert not (a < b)


def test_repr_bool_hash() -> None:
    assert repr(array('i', [1, 2, 3])) == "array('i', [1, 2, 3])"
    assert repr(array('d', [1.5])) == "array('d', [1.5])"
    assert repr(array('B')) == "array('B')"
    assert bool(array('i')) == False
    assert bool(array('i', [0])) == True
    raised: bool = False
    try:
        hash(array('i', [1]))
    except TypeError:
        raised = True
    assert raised


def test_copy_and_aliasing() -> None:
    a: array[int] = array('i', [1, 2, 3])
    c = a.__copy__()
    c.append(4)
    assert a.tolist() == [1, 2, 3]
    assert c.tolist() == [1, 2, 3, 4]
    a.extend(a)
    assert a.tolist() == [1, 2, 3, 1, 2, 3]


def test_extend_forms() -> None:
    a: array[int] = array('i', [1])
    a.extend([2, 3])
    a.extend(array('i', [4]))
    a.extend(range(5, 7))
    assert a.tolist() == [1, 2, 3, 4, 5, 6]
    raised: bool = False
    try:
        a.extend(array('h', [1]))
    except TypeError:
        raised = True
    assert raised


def test_float_narrowing_and_ops() -> None:
    f: array[float] = array('f', [0.5, 1e40])
    assert f[0] == 0.5
    assert f[1] > 1e39
    d: array[float] = array('d', [0.25, 0.5])
    d[0] += 0.25
    assert d[0] == 0.5
    assert d.index(0.5) == 0
    assert d.count(0.5) == 2
    assert 0.5 in d
    assert 0.75 not in d


def test_generic_consumers() -> None:
    a: array[int] = array('i', [4, 5, 6])
    assert total_of(a) == 15
    assert first_of(a) == 4
    bump(a)
    assert a.tolist() == [7, 5, 6, 99]
    assert sum(a) == 117
    assert max(a) == 99
    assert sorted(a) == [5, 6, 7, 99]
    assert list(a) == [7, 5, 6, 99]
    seen: list[int] = []
    for i, v in enumerate(a):
        seen.append(i * v)
    assert seen == [0, 5, 12, 297]
    assert list(reversed(a)) == [99, 6, 5, 7]


def test_frombytes_shared_storage() -> None:
    a: array[int] = array('H', [1, 258])
    raw = a.tobytes()
    b: array[int] = array('H')
    b.frombytes(raw)
    assert b == a
    b.frombytes(bytearray(raw))
    assert len(b) == 4
    raised: bool = False
    try:
        b.frombytes(b"abc")
    except ValueError:
        raised = True
    assert raised


def test_overflow_by_typecode() -> None:
    a: array[int] = array('I', [0])
    raised: bool = False
    try:
        a.append(-1)
    except OverflowError:
        raised = True
    assert raised
    raised = False
    try:
        a.append(4294967296)
    except OverflowError:
        raised = True
    assert raised
    q: array[int] = array('q', [0])
    q.append(9223372036854775807)
    assert q[1] == 9223372036854775807


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_identity_forms, test_identity_forms.__name__)
    registry.add_test_method(test_float_initializer_retargeting, test_float_initializer_retargeting.__name__)
    registry.add_test_method(test_itemsize_table, test_itemsize_table.__name__)
    registry.add_test_method(test_long_values_full_width, test_long_values_full_width.__name__)
    registry.add_test_method(test_slicing, test_slicing.__name__)
    registry.add_test_method(test_negative_index_and_errors, test_negative_index_and_errors.__name__)
    registry.add_test_method(test_slice_assignment, test_slice_assignment.__name__)
    registry.add_test_method(test_delete, test_delete.__name__)
    registry.add_test_method(test_insert_pop_remove_reverse_clear, test_insert_pop_remove_reverse_clear.__name__)
    registry.add_test_method(test_insert_overflow, test_insert_overflow.__name__)
    registry.add_test_method(test_byteswap_and_buffer_info, test_byteswap_and_buffer_info.__name__)
    registry.add_test_method(test_arithmetic, test_arithmetic.__name__)
    registry.add_test_method(test_comparison, test_comparison.__name__)
    registry.add_test_method(test_repr_bool_hash, test_repr_bool_hash.__name__)
    registry.add_test_method(test_copy_and_aliasing, test_copy_and_aliasing.__name__)
    registry.add_test_method(test_extend_forms, test_extend_forms.__name__)
    registry.add_test_method(test_float_narrowing_and_ops, test_float_narrowing_and_ops.__name__)
    registry.add_test_method(test_generic_consumers, test_generic_consumers.__name__)
    registry.add_test_method(test_frombytes_shared_storage, test_frombytes_shared_storage.__name__)
    registry.add_test_method(test_overflow_by_typecode, test_overflow_by_typecode.__name__)
