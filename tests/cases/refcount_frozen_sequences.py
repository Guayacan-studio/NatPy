# natpy-test: kind=case expect=run
# summary: refcount-elision Phases 3e-3g -- frozen regions over byte sequences, arrays and field chains: a `for` or
#   `while` whose body cannot change a list hoists the storage of every `bytes`, `bytearray`, `array` or field-chain
#   list it indexes, dispatches an array on its typecode once, guards affine indexes (`at + w`, `y * pitch + x * 4`)
#   once at entry and keeps calls of loop-safe functions. Every guard that fails falls back to the checked loop, so
#   IndexError, OverflowError and ValueError are raised at the same element, after the same stores, as CPython.
#   Also: constant indexes into a display list, `array(tc, [...])`, `xs.extend([...])` and unstepped slice copies.
# exercises: refcount-elision.md, store-effects.md, collections.md

from __future__ import annotations
from array import array
from dataclasses import dataclass
from typing import final
from test_registry import ITestRegistry
from natpy import value_type


@dataclass
@value_type
class P:
    x: float
    y: float


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def clamp01(v: float) -> float:
    if v < 0.0:
        return 0.0
    return min(v, 1.0)


@final
class Tracker:
    words: int
    shadow: array[int]
    items: list[float]
    count: int

    def __init__(self, words: int, rows: int) -> None:
        self.words = words
        self.shadow = array("q", [0] * (words * rows))
        self.items = [float(i) for i in range(rows)]
        self.count = rows

    def differs(self, row: int, key: int, src: array[int]) -> bool:
        at = row * self.words
        base = key * self.words
        for w in range(self.words):
            if src[at + w] != self.shadow[base + w]:
                return True
        return False

    def remember(self, row: int, key: int, src: array[int]) -> None:
        at = row * self.words
        base = key * self.words
        for w in range(self.words):
            self.shadow[base + w] = src[at + w]

    def total(self) -> float:
        s = 0.0
        k = 0
        while k < self.count:
            s += self.items[k]
            k += 1
        return s

    def blended(self, t: float) -> float:
        s = 0.0
        for i in range(self.count):
            s += clamp01(lerp(self.items[i], 1.0, t) / 4.0)
        return s


def sum_array(a: array[float]) -> float:
    s = 0.0
    for i in range(len(a)):
        s += a[i]
    return s


def scale_into(dst: array[int], src: array[int], k: int) -> None:
    for i in range(len(src)):
        dst[i] = src[i] * k


def grow(source: bytes, width: int, height: int, pitch: int) -> bytearray:
    out_pitch = width * 4
    pixels = bytearray(out_pitch * height)
    for y in range(height):
        for x in range(width):
            v = source[y * pitch + x * 4 + 3]
            if v > 0:
                at = y * out_pitch + x * 4
                pixels[at] = 255
                pixels[at + 3] = v
    return pixels


def mirror(xs: list[int], n: int) -> int:
    s = 0
    for i in range(n):
        s += xs[n - 1 - i] * (i + 1)
    return s


def store_bytes(b: bytearray, values: list[int]) -> None:
    for i in range(len(values)):
        b[i] = values[i]


def nine(x: float, w: float, cw: float) -> float:
    xs = [x, x + cw, x + w - cw, x + w]
    xs[1] = xs[1] * 2.0
    return xs[2] - xs[1] + xs[3] + xs[-1]


@final
class Edits:
    ops: array[int]
    vals: list[int]

    def __init__(self) -> None:
        self.ops = array("i")
        self.vals = []

    def add(self, op: int, key: int, a: int) -> None:
        self.ops.extend([op, key, a, op + key])
        self.vals.extend([op, 2 * key])


def custom(r: P) -> array[float]:
    return array("f", [r.x, r.y, 1, 0.5])


def check_typecode(src: array[int], dst: array[int]) -> None:
    t = Tracker(3, 2)
    assert t.differs(1, 0, src)
    t.remember(1, 0, src)
    assert not t.differs(1, 0, src)
    assert list(t.shadow) == [4, 5, 6, 0, 0, 0]
    scale_into(dst, src, 2)
    assert list(dst) == [2, 4, 6, 8, 10, 12]


def test_arrays_by_typecode() -> None:
    zeros = [0, 0, 0, 0, 0, 0]
    check_typecode(array("b", [1, 2, 3, 4, 5, 6]), array("b", zeros))
    check_typecode(array("B", [1, 2, 3, 4, 5, 6]), array("B", zeros))
    check_typecode(array("h", [1, 2, 3, 4, 5, 6]), array("h", zeros))
    check_typecode(array("H", [1, 2, 3, 4, 5, 6]), array("H", zeros))
    check_typecode(array("i", [1, 2, 3, 4, 5, 6]), array("i", zeros))
    check_typecode(array("I", [1, 2, 3, 4, 5, 6]), array("I", zeros))
    check_typecode(array("l", [1, 2, 3, 4, 5, 6]), array("l", zeros))
    check_typecode(array("L", [1, 2, 3, 4, 5, 6]), array("L", zeros))
    check_typecode(array("q", [1, 2, 3, 4, 5, 6]), array("q", zeros))
    check_typecode(array("Q", [1, 2, 3, 4, 5, 6]), array("Q", zeros))
    assert sum_array(array("f", [1.0, 2.5, 3.0])) == 6.5
    assert sum_array(array("d", [1.0, 2.5])) == 3.5


def test_failed_guards_raise_like_cpython() -> None:
    t = Tracker(3, 2)
    src = array("q", [1, 2, 3, 4, 5, 6, 7])
    raised = False
    try:
        t.remember(1, 1, src)  # shadow[3..5] fine, src[3..5] fine
        t.remember(2, 0, src)  # src[6] fine, src[7] out of range after one store
    except IndexError as e:
        raised = True
        assert str(e) == "array index out of range"
    assert raised
    assert list(t.shadow) == [7, 0, 0, 4, 5, 6]
    small = array("b", [0, 0, 0])
    try:
        scale_into(small, array("b", [1, 100, 2]), 2)
        assert False
    except OverflowError:
        pass
    assert list(small) == [2, 0, 0]


def test_bytes_and_bytearrays() -> None:
    px = grow(bytes([1, 2, 3, 4, 5, 6, 7, 8]), 2, 1, 8)
    assert list(px) == [255, 0, 0, 4, 255, 0, 0, 8]
    b = bytearray(3)
    try:
        store_bytes(b, [7, 300, 9])
        assert False
    except ValueError as e:
        assert str(e) == "byte must be in range(0, 256)"
    assert list(b) == [7, 0, 0]
    try:
        store_bytes(b, [1, 2, 3, 4])
        assert False
    except IndexError as e:
        assert str(e) == "bytearray index out of range"
    assert list(b) == [1, 2, 3]


def test_fields_while_and_calls() -> None:
    t = Tracker(1, 4)
    assert t.total() == 6.0
    assert t.blended(0.5) == 1.25
    assert mirror([1, 2, 3], 3) == 3 * 1 + 2 * 2 + 1 * 3
    try:
        mirror([1, 2], 3)
        assert False
    except IndexError:
        pass


def test_allocations() -> None:
    assert nine(1.0, 10.0, 2.0) == 9.0 - 6.0 + 11.0 + 11.0
    e = Edits()
    e.add(1, 2, 3)
    e.add(4, 5, 6)
    assert list(e.ops) == [1, 2, 3, 3, 4, 5, 6, 9]
    assert e.vals == [1, 4, 4, 10]
    assert list(custom(P(1.5, 2.5))) == [1.5, 2.5, 1.0, 0.5]
    bad = array("b")
    try:
        bad.extend([1, 1000])
        assert False
    except OverflowError:
        pass
    assert list(bad) == [1]


def test_slice_copies() -> None:
    d = array("f", [0.0] * 8)
    s = array("f", [1.0, 2.0, 3.0, 4.0])
    d[2:6] = s[0:4]
    assert list(d) == [0.0, 0.0, 1.0, 2.0, 3.0, 4.0, 0.0, 0.0]
    d[0:3] = s[1:2]
    assert list(d) == [2.0, 2.0, 3.0, 4.0, 0.0, 0.0]
    try:
        d[0:2] = array("d", [1.0, 2.0])[0:2]
        assert False
    except TypeError:
        pass
    b = bytearray(b"hello world")
    b[0:5] = b[6:11]
    assert b == bytearray(b"world world")
    ps = [P(1.0, 2.0), P(3.0, 4.0), P(5.0, 6.0)]
    ps[0:2] = ps[1:3]
    assert [p.x for p in ps] == [3.0, 5.0, 5.0]
    xs = [1, 2, 3, 4, 5]
    xs[1:4] = xs[0:3]
    assert xs == [1, 1, 2, 3, 5]


def siblings(buf: bytearray, a: int, b: int) -> int:
    s = 0
    for _ in range(1):
        for i in range(a):
            s += buf[i]
        for j in range(b):
            s += buf[j]
    return s


def local_bound(buf: bytearray, rows: int, width: int) -> int:
    s = 0
    for _ in range(rows):
        cols = width + 1
        for x in range(cols):
            s += buf[x]
    return s


class Maybe:
    data: bytearray | None

    def __init__(self, data: bytearray | None) -> None:
        self.data = data

    def total(self, n: int) -> int:
        s = 0
        for i in range(n):
            if self.data is not None:
                s += self.data[i]
        return s


class Counter:
    n: int

    def __init__(self) -> None:
        self.n = 0


def constructs(xs: list[int]) -> int:
    s = 0
    for i in range(len(xs)):
        c = Counter()
        s += xs[i] + c.n
    return s


def stale_else(xs: list[int], n: int) -> int:
    s = 0
    i = 5
    for _ in range(1):
        for i in range(n):
            s += xs[i]
        else:
            s += xs[i]
    return s


def test_guard_edges() -> None:
    try:
        siblings(bytearray(4), 4, 100)
        assert False
    except IndexError:
        pass
    assert siblings(bytearray(b"\x01\x02\x03\x04"), 2, 4) == 3 + 10
    assert local_bound(bytearray(b"\x01\x01\x01"), 2, 2) == 6
    try:
        local_bound(bytearray(2), 1, 2)
        assert False
    except IndexError:
        pass
    assert Maybe(None).total(3) == 0
    assert Maybe(bytearray(b"\x01\x02\x03")).total(3) == 6
    assert constructs([1, 2, 3]) == 6
    try:
        stale_else([1, 2], 0)
        assert False
    except IndexError:
        pass
    assert stale_else([1, 2], 2) == 1 + 2 + 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_guard_edges, test_guard_edges.__name__)
    registry.add_test_method(test_arrays_by_typecode, test_arrays_by_typecode.__name__)
    registry.add_test_method(test_failed_guards_raise_like_cpython, test_failed_guards_raise_like_cpython.__name__)
    registry.add_test_method(test_bytes_and_bytearrays, test_bytes_and_bytearrays.__name__)
    registry.add_test_method(test_fields_while_and_calls, test_fields_while_and_calls.__name__)
    registry.add_test_method(test_allocations, test_allocations.__name__)
    registry.add_test_method(test_slice_copies, test_slice_copies.__name__)
