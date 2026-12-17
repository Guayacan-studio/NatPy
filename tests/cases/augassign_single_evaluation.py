# natpy-test: kind=case expect=run
# summary: augmented assignment evaluates its target's receiver/container and index exactly once
#   (CPython reads and writes back through one evaluation): `f().x += v` on a field and on a
#   @property, a receiver reached through a side-effecting @property getter, `f()[g()] OP= v` on a
#   list/dict/user `__getitem__`/`__setitem__` class, and slice bounds
# exercises: operators-dunders.md (augmented assignment), classes-inheritance.md §7
from __future__ import annotations
from test_registry import ITestRegistry


class Box:
    f: int
    _p: int
    items: list[int]

    def __init__(self) -> None:
        self.f = 0
        self._p = 0
        self.items = [0, 0, 0]

    @property
    def p(self) -> int:
        return self._p

    @p.setter
    def p(self, v: int) -> None:
        self._p = v


class Holder:
    _box: Box
    box_reads: int

    def __init__(self) -> None:
        self._box = Box()
        self.box_reads = 0

    @property
    def box(self) -> Box:
        self.box_reads += 1
        return self._box


class Grid:
    cells: dict[int, int]

    def __init__(self) -> None:
        self.cells = {}

    def __getitem__(self, key: int) -> int:
        return self.cells.get(key, 0)

    def __setitem__(self, key: int, value: int) -> None:
        self.cells[key] = value


class Log:
    calls: list[str]

    def __init__(self) -> None:
        self.calls = []

    def box(self, b: Box) -> Box:
        self.calls.append("box")
        return b

    def idx(self, i: int) -> int:
        self.calls.append("idx" + str(i))
        return i

    def key(self, k: str) -> str:
        self.calls.append("key:" + k)
        return k

    def data(self, d: list[int]) -> list[int]:
        self.calls.append("data")
        return d

    def grid(self, g: Grid) -> Grid:
        self.calls.append("grid")
        return g


def test_attribute_receiver_once() -> None:
    log = Log()
    b = Box()
    log.box(b).f += 1
    log.box(b).p += 2
    log.box(b).p *= 5
    assert log.calls == ["box", "box", "box"]
    assert b.f == 1
    assert b.p == 10


def test_receiver_through_property_once() -> None:
    h = Holder()
    h.box.f += 3
    h.box.p += 4
    h.box.items[1] += 6
    assert h.box_reads == 3
    assert h._box.f == 3
    assert h._box.p == 4
    assert h._box.items == [0, 6, 0]


def test_subscript_parts_once() -> None:
    log = Log()
    b = Box()
    data = [10, 20, 30, 40]
    table: dict[str, int] = {"a": 1}
    g = Grid()
    log.box(b).items[log.idx(1)] += 5
    log.data(data)[log.idx(2)] -= 1
    table[log.key("a")] *= 7
    log.grid(g)[log.idx(3)] += 9
    log.grid(g)[log.idx(3)] += 1
    log.data(data)[log.idx(0):log.idx(2)] += [99]
    assert log.calls == ["box", "idx1", "data", "idx2", "key:a", "grid", "idx3", "grid", "idx3",
                         "data", "idx0", "idx2"]
    assert b.items == [0, 5, 0]
    assert data == [10, 20, 99, 29, 40]
    assert table == {"a": 7}
    assert g[3] == 10


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_attribute_receiver_once, test_attribute_receiver_once.__name__)
    registry.add_test_method(test_receiver_through_property_once, test_receiver_through_property_once.__name__)
    registry.add_test_method(test_subscript_parts_once, test_subscript_parts_once.__name__)
