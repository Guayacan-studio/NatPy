# natpy-test: kind=case expect=run
# summary: value types where a reference class is the usual case: a constructor that stores into another object or
#   gives its base a walrus, static, class and keyword-only generator methods, a closure in a generator method,
#   bound methods, comparisons and calls through dunders, sequences without __reversed__, deep copies of a
#   value that holds itself
# exercises: 01-type-system/value-vs-reference.md, 01-type-system/dataclasses.md, 03-semantics/dunder-methods.md
from __future__ import annotations

import copy
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from natpy import value_type
from test_registry import ITestRegistry
LOG: list[str] = []


class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


@value_type
@dataclass
class Base:
    a: int

    def pick[T](self, x: T) -> T:
        return x

    def one(self) -> int:
        return self.a


@value_type
class Der(Base):
    b: int

    def __init__(self, box: Box, a: int) -> None:
        super().__init__((y := a) + 1)
        box.v = y
        self.b = y + 10

    def pick2(self) -> int:
        return super().pick(7) + super().one() + Base.pick(self, 1)

    def via(self) -> int:
        f = lambda: Base.one(self)
        return Base.one(self) + f()


@value_type
class Gen:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    @staticmethod
    def count(k: int) -> Iterator[int]:
        for i in range(k):
            yield i

    @classmethod
    def twice(cls, k: int) -> Iterator[int]:
        yield k
        yield k

    def each(self, by: int, *, plus: int) -> Iterator[int]:
        for i in range(self.n):
            yield i * by + plus

    def closures(self) -> Iterator[int]:
        f = lambda: self.n
        yield f()

    def bound(self) -> int:
        f = self.scaled
        return f(2)

    def scaled(self, k: int) -> int:
        return self.n * k

    def boxed(self) -> object:
        o: object = self
        return o


@value_type
class Vec:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def __add__(self, o: Vec) -> Vec:
        LOG.append("add")
        return Vec(self.x + o.x, self.y + o.y)

    def __lt__(self, o: Vec) -> bool:
        return self.x < o.x

    def __call__(self, k: int) -> int:
        return self.x * k

    def __len__(self) -> int:
        return 2

    def __getitem__(self, i: int) -> int:
        return self.x if i == 0 else self.y

    def total(self, xs: list[Vec]) -> Vec:
        t = Vec(0, 0)
        for x in xs:
            t += x
        t += self
        return t

    def less(self, o: Vec) -> bool:
        return o < self

    @staticmethod
    def make(k: int) -> Vec:
        return Vec(k, k)


@value_type
class Del:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        DEAD.append(self.n)

    def two(self) -> int:
        return self.n * 2
DEAD: list[int] = []


def dels() -> int:
    return sum([Del(1).two(), Del(2).two()])


@value_type
class Der2(Base):
    def __init__(self, a: int) -> None:
        super().__init__(Der2.three() + a)

    @staticmethod
    def three() -> int:
        return 3


@value_type
@dataclass
class Tree:
    n: int
    kids: list[Tree]


@value_type
@dataclass
class Pt:
    n: int
    xs: list[int]

    def cp(self) -> Pt:
        return copy.deepcopy(self)


@dataclass
class Rec:
    n: int
    xs: list[int]

    def cp(self) -> Rec:
        return copy.deepcopy(self)


def mk(n: int) -> Vec:
    return Vec(n, n)


def use(f: Callable[[int], Iterator[int]]) -> int:
    return sum(f(3))


def test_value_types() -> None:
    b = Box(0)
    d = Der(b, 4)
    assert d.a == 5
    assert d.b == 14
    assert b.v == 4
    assert d.pick2() == 13
    assert d.via() == 10
    assert Base.pick(d, 8) == 8
    assert Base.one(d) == 5
    g = Gen(3)
    assert str(list(Gen.count(3))) == '[0, 1, 2]'
    assert str(list(Gen.twice(4))) == '[4, 4]'
    assert str(list(g.each(2, plus=1))) == '[1, 3, 5]'
    assert str(list(g.closures())) == '[3]'
    assert g.bound() == 6
    v = Vec(1, 2)
    v += Vec(3, 4)
    assert v.x == 4
    assert v.y == 6
    assert str(LOG) == "['add']"
    assert v.total([Vec(1, 1)]).x == 5
    assert v.less(Vec(0, 0))
    assert v < Vec(9, 9)
    assert v(5) == 20
    assert str(list(reversed(v))) == '[6, 4]'
    assert mk(3).make(2).x == 2
    assert dels() == 6
    assert Der2(1).a == 4
    t = Tree(1, [Tree(2, [])])
    u = copy.deepcopy(t)
    assert u.n == 1
    assert u.kids[0].n == 2
    assert str(copy.deepcopy(Pt(1, [2])).xs) == '[2]'
    assert Pt(5, [2]).cp().n == 5
    assert str(Rec(6, [1]).cp().xs) == '[1]'
    assert str(copy.deepcopy((None, [1]))) == '(None, [1])'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_value_types, test_value_types.__name__)
