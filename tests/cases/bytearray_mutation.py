# natpy-test: kind=case expect=run
# summary: bytearray mutation surface -- item/slice assignment, del, append/extend/insert/pop/remove, in-place operators, range checks
# exercises: collections.md §8, builtins.md, unions.md §2, dunder-methods.md §7

from __future__ import annotations
from test_registry import ITestRegistry


# ---- item and slice assignment ----

def test_bytearray_item_assignment() -> None:
    ba: bytearray = bytearray(b"abcdef")
    ba[0] = 65
    ba[-1] = 70
    assert ba == bytearray(b"AbcdeF")
    ba[2] += 1
    assert ba[2] == 100
    ba[1] -= 1
    assert ba[1] == 97
    ba[3] = ba[3] + 2
    assert ba[3] == 102
    caught: bool = False
    try:
        ba[0] = 300
    except ValueError:
        caught = True
    assert caught
    caught = False
    try:
        ba[0] = -1
    except ValueError:
        caught = True
    assert caught
    caught = False
    try:
        ba[6] = 1
    except IndexError:
        caught = True
    assert caught
    caught = False
    try:
        ba[0] += 256
    except ValueError:
        caught = True
    assert caught


def test_bytearray_slice_assignment() -> None:
    ba: bytearray = bytearray(b"abcdef")
    ba[1:3] = b"XYZ"
    assert ba == bytearray(b"aXYZdef")
    ba[1:4] = b""
    assert ba == bytearray(b"adef")
    ba[:0] = bytearray(b">>")
    assert ba == bytearray(b">>adef")
    ba[::2] = b"123"
    assert ba == bytearray(b"1>2d3f")
    ba[:] = [104, 105]
    assert ba == bytearray(b"hi")
    ba[len(ba):] = b"!"
    assert ba == bytearray(b"hi!")
    ba[:] = ba
    assert ba == bytearray(b"hi!")
    ba[::-1] = b"abc"
    assert ba == bytearray(b"cba")
    caught: bool = False
    try:
        ba[::2] = b"xyz"
    except ValueError:
        caught = True
    assert caught
    caught = False
    try:
        ba[0:1] = [256]
    except ValueError:
        caught = True
    assert caught


# ---- deletion ----

def test_bytearray_deletion() -> None:
    ba: bytearray = bytearray(b"abcdefgh")
    del ba[0]
    assert ba == bytearray(b"bcdefgh")
    del ba[-1]
    assert ba == bytearray(b"bcdefg")
    del ba[1:3]
    assert ba == bytearray(b"befg")
    del ba[::2]
    assert ba == bytearray(b"eg")
    del ba[:]
    assert len(ba) == 0
    caught: bool = False
    try:
        del ba[0]
    except IndexError:
        caught = True
    assert caught
    wide: bytearray = bytearray(range(10))
    del wide[1::3]
    assert wide == bytearray([0, 2, 3, 5, 6, 8, 9])
    del wide[::-1]
    assert len(wide) == 0


# ---- growth and removal methods ----

def test_bytearray_methods() -> None:
    ba: bytearray = bytearray()
    ba.append(1)
    ba.append(2)
    ba.extend(b"\x03\x04")
    ba.extend([5, 6])
    ba.extend(bytearray(b"\x07"))
    assert ba == bytearray(range(1, 8))
    ba.extend(ba)
    assert len(ba) == 14
    ba.clear()
    assert len(ba) == 0
    ba.extend(b"abc")
    ba.insert(0, 90)
    ba.insert(2, 91)
    ba.insert(100, 92)
    ba.insert(-100, 93)
    assert ba == bytearray([93, 90, 97, 91, 98, 99, 92])
    assert ba.pop() == 92
    assert ba.pop(0) == 93
    assert ba.pop(-2) == 98
    assert ba == bytearray([90, 97, 91, 99])
    ba.remove(91)
    assert ba == bytearray([90, 97, 99])
    ba.reverse()
    assert ba == bytearray([99, 97, 90])
    copy: bytearray = ba.copy()
    copy.append(0)
    assert len(ba) == 3 and len(copy) == 4
    caught: bool = False
    try:
        ba.remove(200)
    except ValueError:
        caught = True
    assert caught
    caught = False
    try:
        ba.append(256)
    except ValueError:
        caught = True
    assert caught
    caught = False
    try:
        bytearray().pop()
    except IndexError:
        caught = True
    assert caught
    caught = False
    try:
        ba.insert(0, -1)
    except ValueError:
        caught = True
    assert caught


# ---- in-place operators, cross-type equality ----

def test_bytearray_inplace_operators() -> None:
    ba: bytearray = bytearray(b"ab")
    alias: bytearray = ba
    ba += b"cd"
    assert alias == bytearray(b"abcd")
    ba += bytearray(b"e")
    assert alias == bytearray(b"abcde")
    ba *= 2
    assert alias == bytearray(b"abcdeabcde")
    ba *= 0
    assert len(alias) == 0
    frozen: bytes = bytes(b"xy")
    bytearray_from_bytes: bytearray = bytearray(frozen)
    bytearray_from_bytes.append(122)
    assert frozen == b"xy" and bytearray_from_bytes == b"xyz"
    assert bytes(bytearray_from_bytes) == b"xyz"
    assert bytearray(b"a") == b"a" and b"a" == bytearray(b"a")
    assert bytearray(b"a") != b"b"
    assert not (bytearray(b"a") == bytearray(b"b"))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bytearray_item_assignment, test_bytearray_item_assignment.__name__)
    registry.add_test_method(test_bytearray_slice_assignment, test_bytearray_slice_assignment.__name__)
    registry.add_test_method(test_bytearray_deletion, test_bytearray_deletion.__name__)
    registry.add_test_method(test_bytearray_methods, test_bytearray_methods.__name__)
    registry.add_test_method(test_bytearray_inplace_operators, test_bytearray_inplace_operators.__name__)
