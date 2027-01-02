# natpy-test: kind=case expect=run
# summary: refcount-elision Phase 3c, element stores -- a frozen region may overwrite elements of a list of plain
#   data (`int`/`float`/`bool`, fixed tuples of them, a `@value_type` with only such fields and no user code in
#   its construction) with `L[k] = v`: the list keeps its storage and length and nothing is released, so it is
#   still read once before the loop, through a mutable `begin()`, and the store writes that storage (unchecked
#   when `k` is provably in range, else against the hoisted length with CPython's IndexError). The value is
#   evaluated before the index; a copy taken before the store keeps its old value; an alias of the list sees each
#   store. A value type with a `str` field or a user `__init__`, a list of lists, a constructor that takes a
#   field default, a call that receives the list, an `append` or a rebound list keep `setitem`;
#   `L[k] += v` stores through the hoisted storage too.
# exercises: refcount-elision.md, value-vs-reference.md, collections.md

from __future__ import annotations
from dataclasses import dataclass
from test_registry import ITestRegistry
from natpy import value_type


@dataclass(frozen=True)
@value_type
class V:
    x: float
    vx: float
    m: float


@dataclass(frozen=True)
@value_type
class Cell:
    v: V
    hits: int


@dataclass(frozen=True)
@value_type
class Named:
    name: str
    n: int


@dataclass(frozen=True)
@value_type
class Defaulted:
    a: int
    b: int = 7


@value_type
@dataclass(init=False)
class Custom:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a * 2


_trace: list[str] = []


def _idx(i: int) -> int:
    _trace.append(f"idx{i}")
    return i


def _val(i: int) -> int:
    _trace.append(f"val{i}")
    return i * 10


# ---- positive: the region writes plain data through the hoisted storage ----

def pair_step(vs: list[V], steps: int) -> None:
    n = len(vs)
    for _ in range(steps):
        for i in range(n):
            vi = vs[i]
            acc = vi.vx
            for j in range(i + 1, n):
                vj = vs[j]
                d = vi.x - vj.x
                acc -= d * vj.m
                vs[j] = V(vj.x, vj.vx + d * vi.m, vj.m)
            vs[i] = V(vi.x, acc, vi.m)
        for k in range(n):
            v = vs[k]
            vs[k] = V(v.x + v.vx, v.vx, v.m)


def scale(xs: list[float], k: float) -> None:
    for i in range(len(xs)):
        xs[i] = xs[i] * k


def prefix_sums(xs: list[int]) -> None:
    for i in range(1, len(xs)):
        xs[i] = xs[i] + xs[i - 1]


def fill_squares(out: list[int]) -> None:
    for i in range(len(out)):
        out[i] = i * i


def swap_pairs(ps: list[tuple[int, int]]) -> None:
    for i in range(len(ps)):
        p = ps[i]
        ps[i] = (p[1], p[0])


def bump_cells(cs: list[Cell]) -> int:
    total = 0
    for i in range(len(cs)):
        c = cs[i]
        cs[i] = Cell(V(c.v.x + 1.0, c.v.vx, c.v.m), c.hits + 1)
        total += c.hits
    return total


def keep_old_copy(vs: list[V]) -> float:
    total = 0.0
    for i in range(len(vs)):
        old: V = vs[i]
        vs[i] = V(old.x + 100.0, old.vx, old.m)
        total += old.x
    return total


def store_last(xs: list[int], v: int) -> None:
    for _ in range(1):
        xs[-1] = v


def store_past_end(xs: list[int]) -> None:
    for i in range(len(xs) + 1):
        xs[i] = -1


def copy_into(dst: list[int], src: list[int]) -> None:
    for i in range(len(dst)):
        dst[i] = src[i] + 1


def store_order(xs: list[int]) -> None:
    for i in range(2):
        xs[_idx(i)] = _val(i)


# ---- negative: no element-store region ----

def named_store(ns: list[Named]) -> None:
    for i in range(len(ns)):
        ns[i] = Named(ns[i].name, ns[i].n + 1)


def nested_store(rows: list[list[int]], spare: list[int]) -> None:
    for i in range(len(rows)):
        rows[i] = spare


def custom_store(cs: list[Custom]) -> None:
    for i in range(len(cs)):
        cs[i] = Custom(cs[i].a)


def defaulted_store(ds: list[Defaulted]) -> None:
    for i in range(len(ds)):
        ds[i] = Defaulted(ds[i].a + 1)


def _touch(xs: list[int]) -> None:
    xs.append(0)


def calls_with_list(xs: list[int]) -> None:
    n = len(xs)
    for i in range(n):
        xs[i] = 1
        if i == 0:
            _touch(xs)


def appends(xs: list[int]) -> None:
    n = len(xs)
    for i in range(n):
        xs[i] = 2
        if i == 0:
            xs.append(9)


def rebinds(xs: list[int], other: list[int]) -> int:
    total = 0
    for i in range(2):
        xs[i] = 5
        total += xs[i]
        xs = other
    return total


def aug_store(xs: list[float]) -> None:
    for i in range(len(xs)):
        xs[i] += 1.5


# ---- tests ----

def test_positive() -> None:
    vs = [V(0.0, 0.0, 1.0), V(4.0, 0.0, 2.0), V(8.0, 0.0, 0.5)]
    pair_step(vs, 3)
    assert [v.x for v in vs] == [9.0, 2.5, -4.0]
    assert [v.vx for v in vs] == [15.0, -2.5, -20.0]
    xs = [1.0, 2.5, -4.0]
    scale(xs, 2.0)
    assert xs == [2.0, 5.0, -8.0]
    ps = [1, 2, 3, 4]
    prefix_sums(ps)
    assert ps == [1, 3, 6, 10]
    out = [0] * 5
    fill_squares(out)
    assert out == [0, 1, 4, 9, 16]
    pairs = [(1, 2), (3, 4)]
    swap_pairs(pairs)
    assert pairs == [(2, 1), (4, 3)]
    cs = [Cell(V(1.0, 0.0, 1.0), 3), Cell(V(2.0, 0.0, 1.0), 5)]
    assert bump_cells(cs) == 8
    assert cs[0] == Cell(V(2.0, 0.0, 1.0), 4) and cs[1] == Cell(V(3.0, 0.0, 1.0), 6)
    ws = [V(1.0, 0.0, 1.0), V(2.0, 0.0, 1.0)]
    assert keep_old_copy(ws) == 3.0
    assert [w.x for w in ws] == [101.0, 102.0]


def test_checked_stores() -> None:
    xs = [1, 2, 3]
    store_last(xs, 9)
    assert xs == [1, 2, 9]
    ys = [5, 6]
    try:
        store_past_end(ys)
        assert False, "expected IndexError"
    except IndexError as e:
        assert str(e) == "list assignment index out of range"
    assert ys == [-1, -1]
    _trace.clear()
    zs = [0, 0]
    store_order(zs)
    assert zs == [0, 10]
    assert _trace == ["val0", "idx0", "val1", "idx1"]


def test_alias() -> None:
    a = [1, 2, 3]
    copy_into(a, a)
    assert a == [2, 3, 4]
    b = [0, 0, 0]
    copy_into(b, [7, 8, 9])
    assert b == [8, 9, 10]


def test_negative() -> None:
    ns = [Named("a", 1), Named("b", 2)]
    named_store(ns)
    assert ns == [Named("a", 2), Named("b", 3)]
    rows = [[1], [2]]
    spare = [0]
    nested_store(rows, spare)
    assert rows == [[0], [0]]
    cs = [Custom(1), Custom(2)]
    custom_store(cs)
    assert [c.a for c in cs] == [4, 8]
    ds = [Defaulted(1, 1)]
    defaulted_store(ds)
    assert ds == [Defaulted(2, 7)]
    xs = [0, 0]
    calls_with_list(xs)
    assert xs == [1, 1, 0]
    ys = [0, 0]
    appends(ys)
    assert ys == [2, 2, 9]
    zs = [0, 0]
    other = [1, 1]
    assert rebinds(zs, other) == 10
    assert zs == [5, 0] and other == [1, 5]
    fs = [0.5, 1.0]
    aug_store(fs)
    assert fs == [2.0, 2.5]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_positive, test_positive.__name__)
    registry.add_test_method(test_checked_stores, test_checked_stores.__name__)
    registry.add_test_method(test_alias, test_alias.__name__)
    registry.add_test_method(test_negative, test_negative.__name__)
