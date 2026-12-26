# natpy-test: kind=case expect=run
# summary: augmented assignments through every target: tuple keys, slices, calls, fields of value types, names the right
#   side rebinds
# exercises: 03-semantics/operators-dunders.md
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


@value_type
@dataclass
class Acc:
    n: int

    def __add__(self, other: Acc) -> Acc:
        return Acc(self.n + other.n * 10)

    def __mul__(self, k: int) -> Acc:
        return Acc(self.n * k)

    def add_to(self, all: Acc) -> Acc:
        all += self
        return all


@value_type
@dataclass
class Vec:
    x: float
    y: float

    def __add__(self, o: Vec) -> Vec:
        return Vec(self.x + o.x, self.y + o.y)


class Grid:
    cells: dict[tuple[int, int], int]
    tail: list[int]
    at: Vec
    name: str

    def __init__(self) -> None:
        self.cells = {(1, 2): 3}
        self.tail = [1, 2, 3, 4]
        self.at = Vec(1.0, 2.0)
        self.name = "g"

    def __getitem__(self, k: tuple[int, int]) -> int:
        return self.cells[k]

    def __setitem__(self, k: tuple[int, int], v: int) -> None:
        self.cells[k] = v

    def make(self) -> Grid:
        self.name += "!"
        return self


class Bag:
    n: int
    got: list[int]

    def __init__(self, n: int) -> None:
        self.n = n
        self.got = []

    def __iadd__(self, x: int) -> Bag:
        self.got.append(x)
        return self

    def __ior__(self, other: Bag) -> Bag:
        self.n |= other.n
        return self

    def join(self, other: Bag) -> Bag:
        other |= self
        return other


def bump(g: Grid, xs: list[int], n: int) -> str:
    n += (n := 5)
    m = n
    n -= (k := n) + 1
    g[1, 2] += 4
    g[(1, 2)] *= 2
    g.make()[1, 2] += (k := 1)
    g.make().tail[1:3] += [9]
    xs[0:1] += [5, 6]
    xs[k] += (k := 2)
    xs[-1] **= 2
    g.at += Vec(1.0, 1.0)
    g.make().at += g.at
    g.tail += xs
    g.cells[1, 2] -= 1
    s = "a"
    s += "b" + s
    s *= 2
    f = 1.0
    f += n
    f /= 4
    b = True
    b &= n > 0
    b |= False
    b ^= True
    return f"{m} {n} {k} {g.cells} {g.tail} {xs} {g.at} {g.name} {s} {f} {b}"


def test_augmented() -> None:
    a = Acc(1)
    a += Acc(2)
    a *= 3
    print(a, Acc(4).add_to(a))
    print(bump(Grid(), [1, 2, 3], 1))
    b = Bag(1)
    b += 5
    b += 6
    print(b.got, b.join(Bag(6)).n)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_augmented, test_augmented.__name__)
