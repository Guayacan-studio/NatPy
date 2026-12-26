# natpy-test: kind=case expect=run
# summary: stores into slices of every kind of sequence, assignments that declare several names at once, module variables as
#   targets, element stores in loops through a field
# exercises: 03-semantics/control-flow.md, 02-runtime-library/collections.md
from __future__ import annotations

from array import array
from collections.abc import Callable, Iterator
from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


total: int = 0
spare: int = 9


def slices(a: list[int], b: list[int], c: list[list[int]], fs: list[float], ba: bytearray, bs: bytes, ar: array[int], ar2: array[int]) -> str:
    a[:] = b[:]
    a[0:1] = b[1:3]
    a[1:2] = c[0]
    a[:0] = c[1][:1]
    a[1:1] = b[:]
    x = list(a)
    a[:] = b[1:] = [7, 8]
    fs[0:1] = [float(q) for q in b[:1]]
    ba[0:2] = bs[1:3]
    ba[2:3] = ba[0:1]
    ar[0:1] = ar2[1:2]
    c[0][0:1] = c[1][0:1]
    return f"{x} {a} {b} {c} {fs} {ba} {ar.tolist()}"


def gen(n: int) -> Iterator[int]:
    for i in range(n):
        yield i


def together(n: int, flag: bool) -> str:
    a, b = c, d = n, n + 1
    e, f = gen(2), None
    g, h = (lambda q: q + 1), n
    i, i = n, n + 5
    j, k = 1.5, "s"
    [l, m] = [n, n * 2]
    o, p = (n, [n])
    _, r = n, n
    s: int | None = 3
    t: list[int] | None = [1]
    s, t = None, None
    u, w = (n, 2) if flag else (3, 4)
    return f"{a}{b}{c}{d}{list(e)}{f}{g(1)}{h}{i}{j}{k}{l}{m}{o}{p}{r}{s}{t}{u}{w}"


def globals_too(n: int) -> int:
    global total, spare
    total, x = n, n
    total, spare = spare, total
    for q in range(3):
        total += q
    for total in range(4):
        x += total
    return total + x + spare


class Me:
    n: int
    items: list[int]
    data: bytearray
    vals: array[int]
    fl: array[float]

    def __init__(self, n: int) -> None:
        self.n = n
        self.items = [0] * 4
        self.data = bytearray(4)
        self.vals = array("i", [0, 0, 0, 0])
        self.fl = array("d", [0.0, 0.0])

    def loop(self) -> int:
        me = self
        while me.n > 0:
            me.n -= 1
        for i in range(4):
            self.items[i] = i * i
            self.items[-1] = i
        for i in range(len(self.data)):
            self.data[i] = i + 250 if i < 3 else 0
            self.vals[i] = self.data[i] + self.items[i]
        for i in range(2):
            self.fl[i] = self.fl[i] + 0.5
            self.fl[-1] += 1.0
        return me.n + sum(self.items) + sum(self.data) + sum(self.vals)


def bytes_error(n: int) -> str:
    m = Me(1)
    try:
        for i in range(4):
            m.data[i] = i + n
    except ValueError as e:
        return str(e)
    return "fine"


def test_stores() -> None:
    print(slices([1, 2, 3], [4, 5, 6], [[9], [10, 11]], [0.5, 1.5], bytearray(b"abcd"), b"wxyz", array("i", [1, 2]), array("i", [3, 4])))
    print(together(3, True), together(4, False))
    print(globals_too(5), total, spare)
    m = Me(3)
    print(m.loop(), m.items, m.data, m.vals.tolist(), m.fl.tolist())
    print(bytes_error(0), bytes_error(254))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_stores, test_stores.__name__)
