# natpy-test: kind=case expect=run
# summary: a dataclass's `__post_init__`: after every field is set, defaults included, once per construction, on the
#   object's own class -- inherited, overridden with `super().__post_init__()`, through `super().__init__()`, on a
#   @value_type, a generic and a frozen class, raising; `field(init=False)`; not run by `deepcopy`, run by `replace`
# exercises: 01-type-system/dataclasses.md §6, §6a

from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import asdict, astuple, dataclass, field, replace
from typing import ClassVar

from natpy import value_type

from test_registry import ITestRegistry


@dataclass
class A:
    n: int
    k: int = 0
    count: ClassVar[int] = 0

    def __post_init__(self) -> None:
        self.k = self.n * 2
        A.count += 1


@dataclass(order=True)
class B(A):
    s: str = "b"


@dataclass(frozen=True)
class C:
    n: int

    def __post_init__(self) -> None:
        if self.n < 0:
            raise ValueError("neg")


@dataclass
class Rect:
    w: float
    h: float = 2.0
    area: float = field(init=False)
    label: str = field(init=False)
    tags: list[str] = field(default_factory=list, init=False)
    last: ClassVar[Rect | None] = None
    scale: int = field(default=3, init=False, repr=False)

    def __post_init__(self) -> None:
        self.area = self.w * self.h
        self.label, self.scale = f"{self.w}x{self.h}", self.scale + 1
        self.tags.append(self.describe())
        Rect.last = self

    def describe(self) -> str:
        return "rect"


@dataclass
class Square(Rect):
    name: str = "sq"

    def __post_init__(self) -> None:
        super().__post_init__()
        self.name += "!"

    def describe(self) -> str:
        return "square"


class Plain(Rect):
    def extra(self) -> str:
        return self.label


class Late(A):
    def __post_init__(self) -> None:
        self.k = -1


class Own(A):
    z: int

    def __init__(self, z: int) -> None:
        super().__init__(z, 5)
        self.z = z


@value_type
@dataclass
class V:
    lo: int
    hi: int
    span: int = field(init=False)
    note: str = field(init=False)

    def __post_init__(self) -> None:
        if self.lo > self.hi:
            self.lo, self.hi = self.hi, self.lo
        self.span = self.width()
        self.note = "v" + str(self.span)

    def width(self) -> int:
        return self.hi - self.lo


@value_type
@dataclass
class W(V):
    tag: str = "t"


@dataclass
class G[T]:
    items: list[T]
    first: T = field(init=False)
    size: int = field(init=False)

    def __post_init__(self) -> None:
        self.first = self.items[0]
        self.size = len(self.items)


@dataclass
class Base2:
    a: int


@dataclass
class Child2(Base2):
    b: str = field(init=False)

    def __post_init__(self) -> None:
        self.b = "c" + str(self.a)


def build(f: Callable[[int], A], n: int) -> A:
    return f(n)


def label_of(r: Rect = Rect(9.0)) -> str:
    return r.label


def test_runs_after_fields() -> None:
    before = A.count
    a = A(4)
    assert repr(a) == "A(n=4, k=8)"
    assert A(4, 5).k == 8
    assert A.count == before + 2
    r = Rect(3.0)
    assert (r.area, r.label, r.tags, r.scale) == (6.0, "3.0x2.0", ["rect"], 4)
    assert Rect.last is r
    assert repr(r) == "Rect(w=3.0, h=2.0, area=6.0, label='3.0x2.0', tags=['rect'])"
    assert r == Rect(3.0)
    assert r != Rect(4.0)


def test_inherited() -> None:
    before = A.count
    b = B(5, s="x")
    assert repr(b) == "B(n=5, k=10, s='x')"
    assert A.count == before + 1
    assert b < B(6)
    s = Square(2.0, 2.0, name="q")
    assert (s.area, s.tags, s.name) == (4.0, ["square"], "q!")
    assert Plain(1.5).extra() == "1.5x2.0"
    assert Late(3).k == -1
    own = Own(4)
    assert (own.n, own.k, own.z) == (4, 8, 4)
    assert Child2(4).b == "c4"


def test_raises() -> None:
    assert C(3).n == 3
    try:
        C(-1)
        assert False
    except ValueError as e:
        assert str(e) == "neg"


def test_value_types() -> None:
    v = V(5, 2)
    assert (v.lo, v.hi, v.span, v.note) == (2, 5, 3, "v3")
    w = W(9, 1, "u")
    assert (w.lo, w.span, w.note, w.tag) == (1, 8, "v8", "u")
    assert replace(v, hi=100).span == 98
    assert copy.deepcopy(v) == v
    assert astuple(v) == (2, 5, 3, "v3")


def test_generic() -> None:
    g = G([1, 2])
    assert (g.first, g.size) == (1, 2)
    assert G(["a"]).first == "a"


def test_replace_and_copies() -> None:
    r = Rect(3.0)
    x = replace(r, w=10.0)
    assert (x.area, x.tags) == (20.0, ["rect"])
    assert x.tags is not r.tags
    last = Rect.last
    y = copy.deepcopy(r)
    y.tags.append("more")
    assert y.scale == r.scale
    assert r.tags == ["rect"]
    assert Rect.last is last
    assert "label" in asdict(r)


def test_built_elsewhere() -> None:
    assert build(A, 7).k == 14
    assert label_of() == "9.0x2.0"
    assert [A(i).k for i in range(3)] == [0, 2, 4]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_runs_after_fields, test_runs_after_fields.__name__)
    registry.add_test_method(test_inherited, test_inherited.__name__)
    registry.add_test_method(test_raises, test_raises.__name__)
    registry.add_test_method(test_value_types, test_value_types.__name__)
    registry.add_test_method(test_generic, test_generic.__name__)
    registry.add_test_method(test_replace_and_copies, test_replace_and_copies.__name__)
    registry.add_test_method(test_built_elsewhere, test_built_elsewhere.__name__)
