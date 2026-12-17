# natpy-test: kind=case expect=run
# summary: custom __getitem__/__setitem__ subscripting (incl. multi-dim) and range-based for-loops over value types
# exercises: operators-dunders.md, 05-stdlib/scope-triage.md range row

from __future__ import annotations
from test_registry import ITestRegistry


# ---- subscript_custom ----

class Grid:
    stored: float

    def __init__(self) -> None:
        self.stored = 0.0

    def __getitem__(self, index: int) -> float:
        return self.stored

    def __setitem__(self, index: int, value: float) -> None:
        self.stored = value


g: Grid = Grid()


def test_subscript_custom() -> None:
    assert g[0] == 0.0
    g[1] = 5.0
    assert g[1] == 5.0


# ---- subscript_multidim ----

class Matrix:
    stored: float
    writes: int

    def __init__(self) -> None:
        self.stored = 0.0
        self.writes = 0

    def __getitem__(self, index: tuple[int, int]) -> float:
        return self.stored

    def __setitem__(self, index: tuple[int, int], value: float) -> None:
        self.stored = value
        self.writes = self.writes + 1


m: Matrix = Matrix()


def test_subscript_multidim() -> None:
    m[0, 0] = 1.0
    assert m[0, 0] == 1.0
    m[2, 5] = 9.5
    assert m[7, 9] == 9.5
    assert m.writes == 2


# ---- range_for_loops ----

def test_range_for_loops() -> None:
    total: int = 0
    for i in range(5):
        total = total + i
    assert total == 10
    total2: int = 0
    count2: int = 0
    for i in range(2, 8):
        total2 = total2 + i
        count2 = count2 + 1
    assert count2 == 6
    assert total2 == 27
    collected: list[int] = list()
    for i in range(10, 0, -2):
        collected.append(i)
    assert len(collected) == 5
    assert collected[0] == 10
    assert collected[4] == 2
    empty_hits: int = 0
    for i in range(5, 2):
        empty_hits = empty_hits + 1
    assert empty_hits == 0
    empty_hits2: int = 0
    for i in range(2, 5, -1):
        empty_hits2 = empty_hits2 + 1
    assert empty_hits2 == 0
    reassign_iterations: int = 0
    for i in range(3):
        i = 100
        reassign_iterations = reassign_iterations + 1
    assert reassign_iterations == 3


# ---- range_value_type ----

def sum_of_range(r: range) -> int:
    total: int = 0
    for i in range(len(r)):
        total = total + r[i]
    return total


r1: range = range(5)


def make_and_pass() -> int:
    r: range = range(1, 6)
    return sum_of_range(r)


def test_range_value_type() -> None:
    assert len(r1) == 5
    assert r1[0] == 0
    assert r1[4] == 4
    assert r1[-1] == 4
    assert r1[-5] == 0
    assert sum_of_range(r1) == 10
    r2: range = range(2, 8)
    assert len(r2) == 6
    assert r2[0] == 2
    assert r2[-1] == 7
    r3: range = range(10, 0, -2)
    assert len(r3) == 5
    assert r3[0] == 10
    assert r3[1] == 8
    assert r3[-1] == 2
    assert len(range(5, 2)) == 0
    assert len(range(2, 5, -1)) == 0
    assert len(range(3, 4)) == 1
    assert len(range(0, 0)) == 0
    assert 3 in range(0, 10)
    assert 10 not in range(0, 10)
    assert 9 in range(10, 0, -1)
    assert 5 not in range(0, 10, 2)
    assert 4 in range(0, 10, 2)
    assert 7 not in range(10, 0, -2)
    assert 8 in range(10, 0, -2)
    assert make_and_pass() == 15


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_subscript_custom, test_subscript_custom.__name__)
    registry.add_test_method(test_subscript_multidim, test_subscript_multidim.__name__)
    registry.add_test_method(test_range_for_loops, test_range_for_loops.__name__)
    registry.add_test_method(test_range_value_type, test_range_value_type.__name__)
