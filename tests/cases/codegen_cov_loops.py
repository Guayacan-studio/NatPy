# natpy-test: kind=case expect=run
# summary: loops at the edge of what a frozen region may hoist, each beside one it does: element stores, calls, containers
#   and locals the loop may or may not change, starts and bounds that prove an index or do not, affine indices, small
#   constant loops, sequences read through fields. Whatever the lowering, the values are Python's
# exercises: 04-compiler-internals/refcount-elision.md §"Phase 3b" to "Phase 3i"
from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Final, final

from natpy import value_type
from test_registry import ITestRegistry

FOUR: Final = 4
NEGATIVE: Final = -3
pairs_of_module: tuple[int, int, int] = (7, 8, 9)
shared: list[int] = [1, 2, 3]


class Node:
    v: int
    kids: list[int]

    def __init__(self, v: int) -> None:
        self.v = v
        self.kids = [v, v + 1]

    def add(self, k: int) -> int:
        self.v += k
        return self.v


@final
class Leaf(Node):
    def twice(self) -> int:
        return self.v * 2


@final
class Plain:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@value_type
@dataclass
class Point:
    x: float
    y: float


@value_type
@dataclass
class Body(Point):
    m: float


@value_type
class Built:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a + 1


class Shade(Enum):
    DARK = 1
    LIGHT = 2


@final
class Grid:
    w: int
    cells: list[int]
    inner: Row
    maybe: Row | None
    data: bytes
    total: int

    def __init__(self, w: int) -> None:
        self.w = w
        self.cells = list(range(w * w))
        self.inner = Row(w)
        self.maybe = Row(w)
        self.data = bytes(range(w * w))
        self.total = 0


@final
class Row:
    cells: list[int]
    nodes: list[Node]
    w: int

    def __init__(self, w: int) -> None:
        self.w = w
        self.cells = [k * 10 for k in range(w)]
        self.nodes = [Node(k) for k in range(w)]


def opaque(x: int) -> int:
    log.append(x)
    return x


def pure(x: int) -> int:
    return x + 1


log: list[int] = []


# --- what a loop over a list may do besides reading it ---------------------------------------------------------------
def membership(xs: list[int], ys: list[int]) -> int:
    n = 0
    for x in xs:
        if opaque(x) in ys:
            n += 1
        if x not in ys:
            n += 10
        if 0 < x < 3:
            n += 100
    return n


def folds(xs: list[int], ys: list[int]) -> list[int]:
    out: list[int] = []
    for x in xs:
        out.append(sum([y * x for y in ys]))
        out.append(sum(y for y in ys))
        out.append(1 if any(opaque(y) > x for y in ys) else 0)
        out.append(max(x, 2))
        out.append(len({y % 2 for y in ys}))
        out.append(sum((y for y in ys), x))
    return out


def adds(xs: list[int], nodes: list[Node]) -> str:
    acc = Node(0)
    seen: set[Node] = set()
    ints: set[int] = set()
    other: list[Node] = []
    for i in range(len(xs)):
        acc.add(xs[i])
        seen.add(nodes[i])
        ints.add(xs[i])
        ints.add(opaque(xs[i]))
        other.append(nodes[i])
    return f"{acc.v} {len(seen)} {len(ints)} {len(other)}"


def dicts(xs: list[int], by_node: dict[Node, int], nodes: list[Node], d: dict[int, int]) -> str:
    total = 0
    objects: dict[int, Node] = {}
    texts: dict[str, int] = {}
    for x in xs:
        total += by_node.get(nodes[0], 5)
        d[x] = d.get(x, 0) + 1
        d[x] += 2
        d[opaque(x)] = 4
        objects[x] = Node(x)
        texts[str(x)] = x
        texts["n"] = total
    return f"{total} {sorted(d.items())} {len(objects)} {sorted(texts)}"


def own_dict_counts(xs: list[int]) -> str:
    d: dict[int, int] = {}
    for x in xs:
        d[x] = 0
        d[x] += x
    e = {k: k for k in xs}
    for x in xs:
        e[x] = x + 1
    return f"{sorted(d.items())} {sorted(e.items())}"


def maths(xs: list[int]) -> float:
    t = 0.0
    for x in xs:
        t += math.sqrt(pure(x))
        t += math.sqrt(opaque(x))
        t = math.floor(t * 1000) / 1000
    return t


def bodies(n: int) -> str:
    bs = [Body(1.0, 2.0, 3.0) for _ in range(n)]
    ps = [Point(0.0, 0.0) for _ in range(n)]
    made = [Built(0) for _ in range(n)]
    for i in range(len(bs)):
        b = bs[i]
        bs[i] = Body(b.x + i, b.y, b.m * 2)
        ps[i] = Point(float(opaque(i)), b.y)
        made[i] = Built(i)
    return f"{[(b.x, b.y, b.m) for b in bs]} {[p.x for p in ps]} {[q.a for q in made]}"


def fields(nodes: list[Node], xs: list[int]) -> str:
    for n in nodes:
        n.v += 1
        n.kids += [n.v]
        n.v += opaque(2)
    ys = list(xs)
    for y in xs:
        ys += [y]
    grown = 0
    for y in ys:
        grown += 1
        if grown < 3:
            ys += [y]
    return f"{[n.v for n in nodes]} {[len(n.kids) for n in nodes]} {len(ys)}"


def shadowed_source(xs: list[int]) -> int:
    t = 0
    for xs in [xs, [9]]:
        t += len(xs)
    for i in range(len(xs)):
        for i in xs:
            t += i
    return t


def generators_inside(xs: list[int]) -> int:
    t = 0
    g = counting(3)
    for x in xs:
        for k in counting(2):
            t += k * x
        for k in g:
            t += k
    return t


def counting(n: int) -> Iterator[int]:
    ys = [5, 6, 7]
    for i in range(n):
        yield ys[i]
    k = 0
    while k < n:
        yield ys[k]
        k += 1


def chained_copies(nodes: list[Node]) -> str:
    a = nodes[0]
    b = nodes[0]
    for n in nodes:
        a = b = n
    last = nodes[0]
    for n in nodes:
        last = n
    else:
        last = nodes[1]
    best: Node | None = None
    for n in nodes:
        if best is None or n.v > best.v:
            best = n
    found: Node = nodes[0]
    for n in nodes:
        found = n
    return f"{a.v} {b.v} {last.v} {best.v if best is not None else -1} {found.v}"


def into_parameter(nodes: list[Node], best: Node) -> int:
    count = 0
    seen = 0
    for n in nodes:
        best = n
        count = n.v
        seen = count
    return best.v + seen


def two_loops_one_name(nodes: list[Node], others: list[Node]) -> int:
    t = 0
    for n in nodes:
        t += n.v
    for n in others:
        t += n.v
        for n in nodes:
            t += n.v
    return t


def rebound_elsewhere(nodes: list[Node]) -> int:
    pick = nodes[0]
    for n in nodes:
        if n.v > 1:
            pick = n
        else:
            pick = Node(50)
    return pick.v


def dict_walks(d: dict[int, Node], names: dict[str, list[int]]) -> str:
    t = 0
    k = -1
    for k, n in d.items():
        t += n.v
    for d2 in names.values():
        t += len(d2)
    for name in names:
        t += len(name)
    for v in d.values():
        t += v.v
        v = Node(1)
        t += v.v
    own = {1: 2}
    for own_key, own in [(1, {3: 4})]:
        t += own_key + len(own)
    return f"{t} {k >= 0}"


def method_values(xs: list[int]) -> int:
    push = xs.append
    n = 0
    for x in range(3):
        push(x)
        n += len(xs)
    return n


def element_stores(xs: list[int], nodes: list[Node], grid: dict[tuple[int, int], int], text: str) -> str:
    for i in range(len(xs)):
        xs[i] = xs[i] + 1
        xs[-1] = 7
        nodes[i] = Node(i)
        grid[i, i + 1] = i
        c = text[i]
        xs[i] += 1 if c == "a" else 2
        part = xs[0:2]
        xs[i] = part[0]
    kept = [Node(3), Node(4)]
    while len(kept) > 1:
        del kept[0]
    return f"{xs} {[n.v for n in nodes]} {sorted(grid)} {kept[0].v}"


# --- indices proved in range, and those that are not -------------------------------------------------------------------
def starts(xs: list[int], k: int) -> list[int]:
    n = len(xs)
    out = [0] * 12
    for i in range(n):
        for j in range(i + 1, n):
            out[0] += xs[j]
        for j in range(1 + i, n):
            out[1] += xs[j]
        for j in range(i - 1, n):
            out[2] += xs[j]
        for j in range(i + k, n):
            out[3] += xs[j]
        for j in range(abs(i), n):
            out[4] += xs[j]
        for j in range(i, n, 2):
            out[5] += xs[j]
        for j in range(i, n):
            for m in range(j, n):
                out[6] += xs[m]
            j -= 1
            for m in range(j, n):
                out[7] += xs[m]
        for j in range(i + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 + 1 - 9, n):
            out[8] += xs[j]
        for j in range(-1, n):
            out[9] += xs[j]
        for j in range(k, n):
            for m in range(j, n):
                out[10] += xs[m]
    for x in xs:
        for j in range(x, n):
            out[11] += xs[j]
    return out


def bounds(xs: list[int], other: Node) -> list[int]:
    out: list[int] = []
    a = b = 0
    n = len(xs)
    other.v = 3
    a = b = 1
    a, b = b, a
    t = 0
    for i in range(n):
        t += xs[i]
    out.append(t + a + b)
    m = len(xs)
    xs.append(9)
    for i in range(m):
        t += xs[i]
    out.append(t)
    p = q = len(xs)
    for i in range(p):
        t += xs[i] + q
    out.append(t)
    for i in range(len(other.kids)):
        t += other.kids[i]
    out.append(t)
    for i in range(FOUR):
        t += xs[i]
    for i in range(NEGATIVE):
        t += xs[i]
    for i in range(0):
        t += xs[i]
    out.append(t)
    i = 0
    for i in range(n):
        t += 1
    else:
        t += xs[i]
        for j in range(i, n):
            t += xs[j]
    out.append(t)
    return out


def tuples(xs: list[int]) -> list[int]:
    t = (3, 5, 7)
    mixed = (1, "b", 2.5)
    first = second = len(t)
    size = len(t)
    out = [0, 0, 0, 0, 0, 0]
    for i in range(3):
        out[0] += t[i]
    for i in range(size):
        out[1] += t[i]
        v = t[i]
        out[1] += v
    for i in range(first):
        out[2] += t[i] + second
    for i in range(1, 3):
        out[3] += t[i]
        out[3] += pairs_of_module[i]
    for i in range(-1, 2):
        out[4] += t[i]
    for i in xs:
        out[5] += t[i - 1]
        i = 0
        out[5] += t[i] + len(mixed)
    return out


def nested_size() -> int:
    t = (1, 2, 3)

    def inside() -> int:
        size = 2
        return size

    size = len(t)
    total = inside()
    for i in range(size):
        total += t[i]
    return total


def tuple_nodes(t: tuple[Node, Node], u: tuple[Node, Node]) -> int:
    total = 0
    for i in range(2):
        n = t[i]
        total += n.v
    for i in range(2):
        m = u[i]
        total += m.v
        u = t
    return total


# --- a list nobody else can reach --------------------------------------------------------------------------------------
def frozen_locals(k: int) -> list[int]:
    a = [1, 2, 3]
    b = [*a, 4]
    c: list[int] = []
    d = [0] * k
    e = 3 * [k]
    f = list(a)
    g = [x for x in a]
    h = a * True
    out = [a[0], a[-1], b[3], len(c), d[0], e[2], f[1], g[2], h[1]]
    for i in range(3):
        d[i] = a[i] + e[i]
        out.append(d[i] + f[i] + g[i])

    def reads() -> int:
        return a[1]

    look = lambda i: b[i]
    out.append(reads() + look(0))
    return out


def comprehension_targets(xs: list[int]) -> list[int]:
    ys = [xs[i] for i in range(len(xs))]
    zs = [ys[i] + sum(ys[j] for j in range(i)) for i in range(len(ys))]
    return ys + zs


# --- small constant loops ----------------------------------------------------------------------------------------------
def unrolled(xs: list[int], k: int) -> int:
    t = 0
    for i in range(3):
        for j in range(i, 3):
            t += xs[i] * xs[j]
        for j in range(i + 1, 3):
            t += xs[i] - xs[j]
        for j in range(1 + i, 3):
            t += xs[j]
        for j in range(i - 1, 3):
            t += xs[j]
        for j in range(k, 3):
            t += xs[j]
        for j in range(k + 1, 3):
            t += xs[j]
        for j in range(i + k, 3):
            t += xs[j]
        for j in range(abs(i), 3):
            t += xs[j]
    for i in range(9):
        for j in range(i, 9):
            t += 1
        for j in range(0, 0):
            t += 1
    for i in range(3):
        i += 1
        for j in range(i, 3):
            t += xs[j]
    return t


# --- borrowed elements -------------------------------------------------------------------------------------------------
def borrowed(nodes: list[Node], maybes: list[Node | None], leaves: list[Leaf], given: Node) -> str:
    t = 0
    after = nodes[0]
    for i in range(len(nodes)):
        a = b = nodes[i]
        t += a.v + b.v
        m = maybes[i]
        if m is not None:
            t += m.v
        given = nodes[i]
        t += given.v
        after = nodes[i]
        t += after.v
        twice = nodes[i]
        t += twice.v
        twice = nodes[0]
        t += twice.v
        wide: Node = leaves[i]
        t += wide.v
        leaf = leaves[i]
        t += leaf.twice()
        if leaf.v > 0:
            late = nodes[i]
        else:
            late = nodes[0]
        t += late.v
    return f"{t} {after.v} {given.v}"


def through_global() -> int:
    global shared
    t = 0
    for i in range(len(shared)):
        t += shared[i]
    shared = [4]
    for x in shared:
        t += x
    return t


# --- sequences read through fields, and affine indices ------------------------------------------------------------------
def through_fields(g: Grid) -> list[int]:
    out = [0] * 9
    for i in range(g.w):
        out[0] += g.cells[i]
        out[1] += g.inner.cells[i]
    for i in range(g.w):
        g.inner = Row(g.w)
        out[2] += g.inner.cells[i]
    for i in range(g.w):
        g.total += 1
        out[3] += g.cells[i]
    h = g
    for i in range(g.w):
        out[4] += h.cells[i]
        h = Grid(2) if i == 0 else g
    if g.maybe is not None:
        for i in range(g.w):
            out[5] += g.maybe.cells[i]
    row = g.maybe
    if row is not None:
        for i in range(row.w):
            out[6] += row.cells[i]
            n = row.nodes[i]
            out[7] += n.v
    for i in range(4):
        out[8] += g.data[i]
    return out


def affine(g: Grid, b: bytes, w: int, t: tuple[int, ...]) -> list[int]:
    out = [0] * 14
    ww = w * w
    for i in range(w):
        for j in range(w):
            out[0] += b[i * w + j]
            out[1] += g.cells[j + g.w * i]
            out[2] += b[len(t) * i + j]
            out[3] += b[-(-i) * w + +j]
            out[4] += b[(i * w + j) // 2]
            out[5] += b[i * j]
            out[6] += b[~i]
            k = i * w
            out[7] += b[k + j] + b[k + j]
            out[8] += b[ww - 1 - (i * w + j)]
            out[9] += b[((((((((j + 1) - 1) + 1) - 1) + 1) - 1) + 1) - 1)]
            for m in range(j, j + 1):
                out[10] += b[i * w + m]
    for i in range(2):
        for j in range(2):
            for k in range(2):
                for m in range(2):
                    out[11] += b[i + j + k + m]
    for i in range(3):
        out[12] += (b[i] + b[i + 1] + b[i + 2] + b[i + 3] + b[i + 4] + b[i + 5] + b[i + 6] + b[i * 2] + b[i * 2 + 1]
                    + b[i * 3])
    scale = 2
    for i in range(3):
        scale = 1 if i > 0 else scale
        out[13] += b[i * scale]
    return out


def while_loops(b: bytes, xs: list[int], n: int) -> int:
    t = 0
    i = 0
    while i < n:
        t += b[i] + xs[i]
        i += 1
    i = 0
    while pure(i) < n:
        t += xs[i]
        i += 1
    i = 0
    while opaque(i) < n:
        t += xs[i]
        i += 1
    return t


def generic_items[T: Grid](g: T) -> int:
    t = 0
    for i in range(g.w):
        t += g.cells[i]
    return t


def shades(n: int) -> int:
    t = 0
    for s in Shade:
        for i in range(n):
            t += i if s is Shade.DARK else 1
    return t + len([s for s in Shade])


def named(s: Shade, k: int) -> int:
    return k if s is Shade.DARK else -k


@final
class Painter:
    def paint(self, s: Shade, n: Node) -> int:
        return named(s, n.v)

    def each(self, nodes: list[Node]) -> Iterator[int]:
        for n in nodes:
            yield n.v


def by_callback(nodes: list[Node], f: Callable[[Node], int]) -> int:
    t = 0
    for n in nodes:
        t += f(n)
    return t


def nodes_of(n: int) -> list[Node]:
    return [Node(k) for k in range(n)]


def test_containers() -> None:
    log.clear()
    xs = [1, 2, 3]
    assert membership([1, 2, 3], [2, 3]) == 212
    assert folds([1, 2], [2, 3]) == [5, 5, 1, 2, 2, 6, 10, 5, 1, 2, 2, 7]
    assert adds([1, 2, 2], nodes_of(3)) == '5 3 2 3'
    assert dicts([1, 2, 1], {}, nodes_of(1), {}) == "15 [(1, 4), (2, 4)] 2 ['1', '2', 'n']"
    assert own_dict_counts([3, 1]) == '[(1, 1), (3, 3)] [(1, 2), (3, 4)]'
    assert maths([3, 8]) == 9.56
    assert bodies(3) == '[(1.0, 2.0, 6.0), (2.0, 2.0, 6.0), (3.0, 2.0, 6.0)] [0.0, 1.0, 2.0] [1, 2, 3]'
    assert fields(nodes_of(2), [1, 2]) == '[3, 4] [3, 3] 6'
    assert shadowed_source([1, 2]) == 12
    assert generators_inside([1, 2]) == 102
    assert dict_walks({1: Node(2)}, {"ab": [1]}) == '10 True'
    assert method_values(xs) == 15
    assert element_stores([1, 2], nodes_of(2), {}, "ab") == '[3, 3] [0, 1] [(0, 1), (1, 2)] 4'
    assert log == [1, 2, 3, 2, 2, 3, 1, 2, 2, 1, 2, 1, 3, 8, 0, 1, 2, 2, 2]


def test_copies() -> None:
    assert chained_copies(nodes_of(3)) == '2 2 1 2 2'
    assert into_parameter(nodes_of(3), Node(9)) == 4
    assert two_loops_one_name(nodes_of(2), nodes_of(3)) == 7
    assert rebound_elsewhere(nodes_of(3)) == 2
    assert borrowed(nodes_of(2), [Node(5), None], [Leaf(1), Leaf(0)], Node(1)) == '13 1 1'
    assert through_global() == 10


def test_indices() -> None:
    assert starts([1, 2, 3, 4], 1) == [20, 20, 40, 20, 30, 17, 65, 89, 20, 56, 80, 20]
    assert bounds([1, 2, 3, 4], Node(1)) == [12, 20, 64, 67, 77, 89]
    assert tuples([1, 2, 3]) == [15, 30, 24, 29, 15, 33]
    assert nested_size() == 8
    assert tuple_nodes((Node(1), Node(2)), (Node(3), Node(4))) == 8
    assert frozen_locals(3) == [1, 3, 4, 0, 0, 3, 2, 3, 2, 6, 9, 12, 3]
    assert comprehension_targets([4, 5, 6]) == [4, 5, 6, 4, 9, 15]
    assert unrolled([1, 2, 3], 1) == 148


def test_fields() -> None:
    assert through_fields(Grid(3)) == [3, 30, 30, 3, 3, 30, 30, 3, 6]
    assert affine(Grid(3), bytes(range(9)), 3, (1, 2, 3)) == [36, 36, 36, 36, 16, 9, 63, 72, 36, 9, 36, 32, 108, 3]
    assert while_loops(b"abcd", [1, 2, 3, 4], 3) == 309
    assert generic_items(Grid(2)) == 1
    assert shades(3) == 8
    assert Painter().paint(Shade.LIGHT, Node(4)) == -4
    assert sum(Painter().each(nodes_of(4))) == 6
    assert by_callback(nodes_of(3), lambda n: n.v * 2) == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_containers, test_containers.__name__)
    registry.add_test_method(test_copies, test_copies.__name__)
    registry.add_test_method(test_indices, test_indices.__name__)
    registry.add_test_method(test_fields, test_fields.__name__)
