# natpy-test: kind=case expect=run
# summary: what counts as assigning a field on every path of `__init__`: a property whose setter stores it, alone, in a
#   tuple, through a chain or on another object; an augmented assignment; a method, a lambda or a static method called on
#   the way that reads only what is assigned; a value type whose empty state is safe or not; a `try` whose body
#   cannot raise
# exercises: 01-type-system/classes-inheritance.md §4b
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from natpy import value_type
from test_registry import ITestRegistry


class Item:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v


@value_type
@dataclass(frozen=True)
class Corner:
    x: int
    y: float


@value_type
@dataclass(frozen=True)
class Marked(Corner):
    name: str


class Setters:
    _one: Item
    _two: Item
    _three: Item
    _four: Item
    _last: Item | None
    count: int
    corner: Corner

    @property
    def one(self) -> Item:
        return self._one

    @one.setter
    def one(self, v: Item) -> None:
        self._one = v

    @property
    def two(self) -> Item:
        return self._two

    @two.setter
    def two(self, v: Item) -> None:
        self._two = self._last = v

    @property
    def three(self) -> Item:
        return self._three

    @three.setter
    def three(self, v: Item) -> None:
        self._three, self.count = v, 3

    @property
    def four(self) -> int:
        return self._four.v

    @four.setter
    def four(self, v: int) -> None:
        self._four.v = v

    @property
    def local(self) -> int:
        return self.count

    @local.setter
    def local(self, v: int) -> None:
        kept = v

    def __init__(self, a: Item) -> None:
        self._four = Item(0)
        self.one = a
        self._two = a
        self.two = a
        self._three = a
        self.three = a
        self.four = 7
        self.local = 5
        self.count += 1


class Peer:
    item: Item

    def __init__(self, other: Peer | None, a: Item) -> None:
        self.item = a
        if other is not None:
            other.item = a

    @property
    def shared(self) -> Item:
        return self.item


class Reads:
    a: Item
    b: Item
    total: int
    twice: Callable[[int], int]

    def __init__(self, a: Item, more: bool) -> None:
        self.a = a
        self.total = 0
        self.total += self.first()
        self.twice = lambda n: n * 2 + self.a.v

        def third(n: int) -> int:
            return n + self.a.v

        self.total += self.twice(1) + third(2) + self.helper(3)
        if more:
            self.b = Item(self.deep())
            return
        else:
            self.b = a

    def first(self) -> int:
        a = self.a
        return a.v

    def deep(self) -> int:
        return self.first() + self.kind()

    @classmethod
    def kind(cls) -> int:
        return 1

    @staticmethod
    def helper(n: int) -> int:
        return n


class Holds:
    corner: Corner
    marked: Marked
    names: list[str]

    def __init__(self, n: int) -> None:
        self.marked = Marked(1, 2.0, "m")
        self.names = []
        while n > 0:
            n -= 1
            self.names += [str(n)]


@dataclass
class Explicit:
    kept: list[int] = field(default_factory=list)
    n: int = 3

    def __init__(self, n: int) -> None:
        self.kept = [n]


class DeadEnd:
    a: Item

    def __init__(self, n: int) -> None:
        if n > 0:
            self.a = Item(n)
            return
        else:
            raise ValueError("n")


class Truthy:
    n: int
    def __init__(self, n: int) -> None:
        self.n = n


class ByTruth:
    v: str
    def __init__(self, p: Truthy | None) -> None:
        try:
            if p:
                self.v = "a"
            else:
                self.v = "b"
        except ValueError:
            print("never")


class ByPair:
    a: str
    b: str
    def __init__(self) -> None:
        try:
            self.a, self.b = "x", "y"
        except ValueError:
            print("never")


class ByTuple:
    a: list[int]
    def __init__(self, t: tuple[int, int], xs: list[int]) -> None:
        try:
            u, w = t
            self.a = [*xs, u, w]
        except ValueError:
            print("never")


class ByKeys:
    a: dict[str, int]
    b: set[int]
    def __init__(self) -> None:
        try:
            self.a = {"k": 1}
            self.b = {1, 2}
        except ValueError:
            print("never")


def test_setters() -> None:
    a = Item(1)
    s = Setters(a)
    assert s.one is a and s.two is a and s.three is a and s.four == 7 and s.count == 4 and s.local == 4
    p = Peer(None, Item(2))
    q = Peer(p, a)
    assert p.item is a and q.shared is a


def test_methods() -> None:
    r = Reads(Item(5), True)
    assert r.total == 5 + 7 + 7 + 3 and r.b.v == 6 and Reads(Item(5), False).b.v == 5
    h = Holds(2)
    assert h.names == ["1", "0"] and h.marked.name == "m"
    h.corner = Corner(1, 2.5)
    assert h.corner.y == 2.5 and Explicit(4).kept == [4] and Explicit(4).n == 3
    assert DeadEnd(2).a.v == 2


def test_a_try_that_cannot_raise() -> None:
    assert ByTruth(None).v == "b" and ByTruth(Truthy(1)).v == "a" and ByPair().a + ByPair().b == "xy"
    assert ByTuple((1, 2), [0]).a == [0, 1, 2] and ByKeys().a == {"k": 1} and len(ByKeys().b) == 2


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_setters, test_setters.__name__)
    registry.add_test_method(test_methods, test_methods.__name__)
    registry.add_test_method(test_a_try_that_cannot_raise, test_a_try_that_cannot_raise.__name__)
