# natpy-test: kind=case expect=run
# summary: the hot shapes of a game's soft-shape batch in one class, so the codegen features interact -- `array`
#   element stores (native `setitem`), homogeneous constexpr `Final` tuple tables read by runtime index in
#   `range(len(T))` loops, a deferred-nullable loop local with method calls dereferenced in place, and
#   literal / concatenated / f-string / `from` raise forms in the same methods (values, exceptions and
#   messages identical to CPython)
# exercises: 02-runtime-library/exceptions.md, 02-runtime-library/tuple.md, refcount-elision.md, 02-runtime-library/collections.md
from __future__ import annotations

from array import array
from typing import Final

from test_registry import ITestRegistry

_UNIT: Final = ((0.0, 1.0), (1.0, 0.0), (0.0, -1.0), (-1.0, 0.0))
_WEIGHTS: Final = (1.5, 2.5, 4.0, 0.5)
_SLOTS: Final = (3, 1, 2, 0)
_KIND_NONE: Final = 0
_KIND_FILL: Final = 1
_KIND_LINE: Final = 2


class Shape:
    tag: str
    uses: int

    def __init__(self, tag: str) -> None:
        self.tag = tag
        self.uses = 0

    def touch(self) -> int:
        self.uses += 1
        return self.uses

    def label(self) -> str:
        return self.tag

    @property
    def weight(self) -> int:
        return len(self.tag)

    def fail(self, n: int) -> int:
        if n > 2 and self.uses >= 0:
            raise ValueError("shape " + self.tag + " failed " + str(n))
        return n


class SoftShapeBatch:
    _kind: int
    _count: int
    _capacity: int
    _verts: array[float]
    _idx: array[int]
    _bytes: bytearray
    _last: Shape | None

    def __init__(self, capacity: int) -> None:
        self._kind = _KIND_NONE
        self._count = 0
        self._capacity = capacity
        self._verts = array("f", [0.0] * (capacity * 8))
        self._idx = array("i", [0] * (capacity * 4))
        self._bytes = bytearray(capacity)
        self._last = None

    def begin(self, kind: int) -> None:
        if self._kind != kind and self._kind != _KIND_NONE:
            raise AssertionError("batch kind changed before flush")
        if self._count >= self._capacity:
            raise IndexError("shape batch capacity exceeded")
        self._kind = kind

    def add_quad(self, kind: int, x: float, y: float, scale: float) -> int:
        self.begin(kind)
        base = self._count * 8
        for i in range(len(_UNIT)):
            self._verts[base + i * 2] = x + _UNIT[i][0] * scale * _WEIGHTS[i]
            self._verts[base + i * 2 + 1] = y + _UNIT[i][1] * scale
        for i in range(len(_SLOTS)):
            self._idx[self._count * 4 + i] = self._count * 4 + _SLOTS[i]
        self._bytes[self._count] = kind + self._count
        self._count += 1
        return self._count

    def checked_slot(self, i: int) -> int:
        return _SLOTS[i]

    def checked_unit(self, i: int) -> float:
        return _UNIT[i][0]

    def reassigned_slot(self) -> int:
        total = 0
        for i in range(len(_SLOTS)):
            total += _SLOTS[i]
            i += 1
            if i > 100:
                break
        return total

    def sum_verts(self) -> float:
        total = 0.0
        for i in range(self._count * 8):
            total += self._verts[i]
        return total

    def sum_idx(self) -> int:
        total = 0
        for i in range(self._count * 4):
            total += self._idx[i]
        return total

    def drain(self, shapes: list[Shape], limit: int) -> int:
        s: Shape
        total = 0
        for s in shapes:
            if s.label() != "skip" and s.weight > 0:
                total += s.touch() + s.weight
                self._last = s
            if total > limit:
                raise ValueError(f"drain over limit {limit}: {total}")
            self._bytes[total % self._capacity] = s.weight
        return total

    def drain_rebind(self, shapes: list[Shape]) -> int:
        s: Shape
        total = 0
        for s in shapes:
            total += s.touch()
            s = Shape("r" + s.label())
            total += s.weight + s.touch()
            self._verts[total % 4] = float(s.weight) * _WEIGHTS[total % len(_WEIGHTS)]
        return total

    def drain_fail(self, shapes: list[Shape]) -> int:
        s: Shape
        total = 0
        for s in shapes:
            total += s.fail(s.touch() + len(s.label()))
        return total

    def last_label(self) -> str:
        if self._last is None:
            raise ValueError("no last shape")
        return self._last.label()

    def store_checked(self, i: int, v: int) -> str:
        try:
            self._idx[i] = v
        except IndexError as e:
            return "IndexError: " + str(e)
        except OverflowError:
            return "OverflowError"
        return "ok"

    def wrap(self, err: Exception) -> None:
        raise RuntimeError("batch: " + str(err)) from err


def test_quads_and_tables() -> None:
    b = SoftShapeBatch(3)
    assert b.add_quad(_KIND_FILL, 1.0, 2.0, 2.0) == 1
    assert b.add_quad(_KIND_FILL, 3.0, 4.0, 0.5) == 2
    print(b.sum_verts(), b.sum_idx(), b._bytes[0], b._bytes[1], b._bytes[2])
    assert b.checked_slot(0) == 3
    assert b.checked_slot(-1) == 0
    assert b.checked_unit(2) == 0.0
    assert b.checked_unit(-4) == 0.0
    for bad in (4, -5, 99):
        try:
            b.checked_slot(bad)
            assert False
        except IndexError as e:
            assert str(e) == "tuple index out of range"
    assert b.reassigned_slot() == 3 + 1 + 2 + 0


def test_raise_forms() -> None:
    b = SoftShapeBatch(2)
    b.begin(_KIND_FILL)
    try:
        b.begin(_KIND_LINE)
        assert False
    except AssertionError as e:
        assert str(e) == "batch kind changed before flush"
    b.add_quad(_KIND_FILL, 0.0, 0.0, 1.0)
    b.add_quad(_KIND_FILL, 0.0, 0.0, 1.0)
    try:
        b.add_quad(_KIND_FILL, 0.0, 0.0, 1.0)
        assert False
    except IndexError as e:
        assert str(e) == "shape batch capacity exceeded"
        assert repr(e) == "IndexError('shape batch capacity exceeded')"
    try:
        b.last_label()
        assert False
    except ValueError as e:
        assert str(e) == "no last shape"
    try:
        b.wrap(KeyError("k"))
        assert False
    except RuntimeError as e:
        assert str(e) == "batch: 'k'"
        assert isinstance(e.__cause__, KeyError)
    print(b.store_checked(0, 2**40))
    print(b.store_checked(99, 1))
    print(b.store_checked(-99, 1))
    print(b.store_checked(1, 7))


def test_deferred_nullable_loops() -> None:
    b = SoftShapeBatch(4)
    shapes = [Shape("ab"), Shape("skip"), Shape("c")]
    print(b.drain(shapes, 100))
    assert b.last_label() == "c"
    assert shapes[0].uses == 1
    try:
        b.drain([Shape("long-tag"), Shape("x")], 3)
        assert False
    except ValueError as e:
        assert str(e) == "drain over limit 3: 9"
    r = b.drain_rebind([Shape("q"), Shape("zz")])
    print(r, b._verts[0], b._verts[1], b._verts[2], b._verts[3])
    try:
        b.drain_fail([Shape("a"), Shape("bc"), Shape("def")])
        assert False
    except ValueError as e:
        assert str(e) == "shape bc failed 3"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_quads_and_tables, test_quads_and_tables.__name__)
    registry.add_test_method(test_raise_forms, test_raise_forms.__name__)
    registry.add_test_method(test_deferred_nullable_loops, test_deferred_nullable_loops.__name__)
