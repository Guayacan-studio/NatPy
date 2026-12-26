# natpy-test: kind=case expect=run
# summary: value types over a base: fields declared again, constructors inherited or written, generic ones, operators, item
#   reads, stores, deletions and membership; enums with generic and keyword-only methods
# exercises: 01-type-system/value-vs-reference.md §2, 03-semantics/operators-dunders.md §6
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum
from typing import Final

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


@value_type
class NoInit:
    pass


@value_type
@dataclass
class VB:
    a: int
    b: int = 2


@value_type
@dataclass
class VC(VB):
    a: int = 5
    c: int = 3


@value_type
@dataclass
class VC2(VB):
    b: int = 7


@value_type
class VI:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


@value_type
@dataclass
class VJ(VI):
    b: int = 4


@value_type
class VK(VI):
    pass


@value_type
class VP(VB):
    pass


@value_type
@dataclass
class VQ(VB):
    z: int = 0

    def __post_init__(self) -> None:
        self.z = self.a + self.b


@value_type
class VG[T](VB):
    def m(self) -> int:
        return self.a

    @classmethod
    def k(cls, x: T) -> T:
        return x

    def __del__(self) -> None:
        pass


@value_type
@dataclass(order=True)
class VO:
    a: int

    def __repr__(self) -> str:
        return "VO"


@value_type
class VL:
    a: int

    def __init__(self, a: int) -> None:
        self.a = a

    def __gt__(self, o: VL) -> bool:
        return self.a > o.a

    def __lt__(self, o: VL) -> bool:
        return self.a < o.a

    def __ge__(self, o: int) -> bool:
        return self.a >= o


@value_type
class VC3:
    LIMIT: Final[int] = 3
    a: int

    def __init__(self, a: int) -> None:
        self.a = a


class Em(Enum):
    pass


class Mixed(Enum):
    A = 1
    B = "b"


class EM(Enum):
    A = 1

    def one(self, *, k: int = 1) -> int:
        return k

    def gen[T](self, t: T, *, k: int = 1) -> T:
        return t

    @staticmethod
    def st(x: int) -> int:
        return x

    @staticmethod
    def sg[T](x: T) -> T:
        return x


def test_x1() -> None:
    assert show(
        VB(1),
        VC(),
        VC2(1),
        VI(1).a,
        VK(3).a,
        VP(1).b,
        VQ(1).z,
        VG[int](1).m(),
        VG[str].k("a"),
        VO(1),
        VO(1) < VO(2),
        VL(1) < VL(2),
        VL(1) >= 1,
    ) == ("VB(a=1, b=2) VC(a=5, b=2, c=3) VC2(a=1, b=7) 1 3 2 3 1 a VO True True True")
    assert show(Mixed.A, Mixed.B.value, EM.A.one(k=3), EM.A.gen("t"), EM.st(3), EM.sg("g"), VC3(1).LIMIT) == (
        "Mixed.A b 3 t 3 g 3"
    )


@value_type
class Grid:
    cells: list[int]
    w: int

    def __init__(self, w: int, cells: list[int]) -> None:
        self.w = w
        self.cells = cells

    def __getitem__(self, k: tuple[int, int]) -> int:
        return self.cells[k[0] * self.w + k[1]]

    def __setitem__(self, k: tuple[int, int], v: int) -> None:
        self.cells[k[0] * self.w + k[1]] = v

    def __delitem__(self, k: tuple[int, int]) -> None:
        del self.cells[k[0] * self.w + k[1]]

    def __contains__(self, v: int) -> bool:
        return v in self.cells

    def __len__(self) -> int:
        return len(self.cells)

    def bump(self) -> None:
        self[0, 0] = self[0, 0] + 1
        self[0, 1] += 5
        del self[1, 1]


@value_type
class Only:
    d: dict[str, object]

    def __init__(self, d: dict[str, object]) -> None:
        self.d = d

    def __setitem__(self, k: str, v: object) -> None:
        self.d[k] = v

    def __contains__(self, k: object) -> bool:
        return k in self.d


@value_type
class Gen[T]:
    xs: list[T]

    def __init__(self, xs: list[T]) -> None:
        self.xs = xs

    def __getitem__(self, i: int) -> T:
        return self.xs[i]

    def __setitem__(self, i: int, v: T) -> None:
        self.xs[i] = v

    def __delitem__(self, i: int) -> None:
        del self.xs[i]

    def __contains__(self, v: T) -> bool:
        return v in self.xs


@value_type
class Both:
    xs: list[int]

    def __init__(self, xs: list[int]) -> None:
        self.xs = xs

    def __getitem__(self, i: int | slice) -> int:
        return self.xs[i] if isinstance(i, int) else len(self.xs[i])

    def __setitem__(self, i: int | str, v: int) -> None:
        self.xs[i if isinstance(i, int) else len(i)] = v


class Holder:
    g: Grid

    def __init__(self, g: Grid) -> None:
        self.g = g


def make(g: Grid) -> Grid:
    return g


def test_value_items() -> None:
    g = Grid(2, [1, 2, 3, 4])
    g[0, 1] = 7
    g[1, 0] += 10
    h = Holder(g)
    h.g[1, 1] = 9
    make(g)[0, 0] = 5
    assert show(g.cells, 7 in g, 8 not in g, len(g)) == ("[5, 7, 13, 9] True True 4")
    g.bump()
    del h.g[0, 0]
    assert show(g.cells, g[0, 1]) == ("[12, 13] 13")
    o = Only({})
    o["a"] = 1
    o["b"] = "x"
    assert show("a" in o, "z" in o, 3 in o, sorted(o.d)) == ("True False False ['a', 'b']")
    x = Gen(["a", "b", "c"])
    x[0] = "q"
    del x[1]
    x[1] += "!"
    assert show(x.xs, "q" in x, x[1]) == ("['q', 'c!'] True c!")
    b = Both([1, 2, 3])
    b[0] = 4
    b["ab"] = 9
    b[1] += 1
    assert show(b.xs, b[0:2], b[2]) == ("[4, 3, 9] 2 9")
    gs = [g, Grid(1, [0])]
    gs[1][0, 0] = 3
    gs[1][0, 0] *= 5
    assert show(gs[1].cells, 15 in gs[1]) == ("[15] True")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_x1, test_x1.__name__)
    registry.add_test_method(test_value_items, test_value_items.__name__)
