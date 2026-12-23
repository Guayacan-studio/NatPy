# natpy-test: kind=case expect=run
# summary: an ordering whose left operand lacks the dunder asks the right one for the reflected one (`a > b` through
#   `__lt__`), for reference and value classes; `self` on either side of a comparison in an interface's method
# exercises: 03-semantics/operators-dunders.md §8

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from natpy import value_type

from test_registry import ITestRegistry


class Version:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __lt__(self, other: Version) -> bool:
        return self.n < other.n

    def __le__(self, other: Version) -> bool:
        return self.n <= other.n


class Patch(Version):
    pass


class Height:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __gt__(self, other: Height) -> bool:
        return self.n > other.n

    def __ge__(self, other: Height) -> bool:
        return self.n >= other.n


@value_type
@dataclass
class Money:
    n: int

    def __lt__(self, o: Money) -> bool:
        return self.n < o.n

    def __ge__(self, o: Money) -> bool:
        return self.n >= o.n


@value_type
@dataclass
class Depth:
    n: int

    def __gt__(self, o: Depth) -> bool:
        return self.n > o.n


class Ranked(ABC):
    @abstractmethod
    def key(self) -> int: ...

    def __lt__(self, other: Ranked) -> bool:
        return self.key() < other.key()

    def __le__(self, other: Ranked) -> bool:
        return not other < self

    def same(self, other: Ranked) -> bool:
        return other == self or self == other

    def differs(self, other: Ranked) -> bool:
        return self is not other and other is not self


class Item(Ranked):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def key(self) -> int:
        return self.n

    def after(self, o: Item) -> bool:
        return o < self

    def at_least(self, o: Ranked) -> bool:
        return o <= self


class Named(ABC):
    @abstractmethod
    def name(self) -> str: ...


class Tagged(Item, Named):
    def name(self) -> str:
        return "t"


def test_reference_classes() -> None:
    a, b = Version(1), Version(2)
    assert b > a
    assert not a > b
    assert b >= a
    assert a >= Version(1)
    assert Patch(3) > b
    assert b > Patch(1)
    x, y = Height(1), Height(2)
    assert x < y
    assert x <= y
    assert not y < x
    assert [h.n for h in sorted([y, x])] == [1, 2]
    assert max(x, y).n == 2
    assert min(b, a).n == 1
    assert max([a, b]).n == 2


def test_value_types() -> None:
    a, b = Money(1), Money(2)
    assert b > a
    assert a <= b
    assert not b <= a
    assert max(a, b).n == 2
    assert [m.n for m in sorted([b, a])] == [1, 2]
    p, q = Depth(1), Depth(2)
    assert p < q
    assert [d.n for d in sorted([q, p])] == [1, 2]
    assert max(p, q).n == 2
    assert min([q, p]).n == 1


def test_self_operands() -> None:
    a, b = Item(1), Item(2)
    r: Ranked = a
    assert a <= b
    assert not b <= a
    assert r < b
    assert b > r
    assert r == a
    assert a == r
    assert a.same(a)
    assert not a.same(b)
    assert a.differs(b)
    assert not a.differs(r)
    assert b.after(a)
    assert b.at_least(r)


def test_unrelated_interfaces() -> None:
    t = Tagged(1)
    r: Ranked = t
    n: Named = t
    other: Named = Tagged(1)
    assert r == n
    assert r != other


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reference_classes, test_reference_classes.__name__)
    registry.add_test_method(test_value_types, test_value_types.__name__)
    registry.add_test_method(test_self_operands, test_self_operands.__name__)
    registry.add_test_method(test_unrelated_interfaces, test_unrelated_interfaces.__name__)
