# natpy-test: kind=case expect=run
# summary: what a call through a base reaches: truth, private statics, generic methods and overrides of other shapes
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import final

from test_registry import ITestRegistry


class Failed(Exception):
    pass


class EmptyFailed(Failed):
    def __len__(self) -> int:
        return 0


class Truth:
    def __bool__(self) -> bool:
        return True


class SizedTruth(Truth):
    def __len__(self) -> int:
        return 0


class FalseTruth(SizedTruth):
    def __bool__(self) -> bool:
        return False


class Bare:
    pass


class SizedBare(Bare):
    def __len__(self) -> int:
        return 0


class Three:
    def __len__(self) -> int:
        return 3


class Zero(Three):
    def __len__(self) -> int:
        return 0


def truths(a: Failed, b: Truth, c: Bare, d: Three, e: SizedTruth) -> list[int]:
    return [1 if a else 0, 1 if b else 0, 1 if c else 0, 1 if d else 0, 1 if e else 0]


def test_truth_a_subclass_redefines() -> None:
    assert truths(Failed(), Truth(), Bare(), Three(), SizedTruth()) == [1, 1, 1, 1, 1]
    assert truths(EmptyFailed(), SizedTruth(), SizedBare(), Zero(), FalseTruth()) == [0, 1, 0, 0, 0]
    assert truths(EmptyFailed(), FalseTruth(), Bare(), Three(), SizedTruth()) == [0, 0, 1, 1, 1]


class Left:
    @staticmethod
    def __private() -> int:
        return 1

    @staticmethod
    def shared() -> int:
        return 2

    def both(self) -> int:
        return self.__private() * 10 + self.shared()


class Right:
    @staticmethod
    def __private() -> int:
        return 3

    @staticmethod
    def shared() -> int:
        return 4

    def right(self) -> int:
        return self.__private()


class LeftRight(Left, Right):
    @staticmethod
    def __private() -> int:
        return 5

    def own(self) -> int:
        return self.__private()


def test_private_statics_of_two_bases() -> None:
    x = LeftRight()
    assert (x.both(), x.right(), x.own(), LeftRight.shared()) == (12, 3, 5, 2)


class Node[T]:
    v: T
    ints: list[Node[int]]
    pairs: list[tuple[int, T]]

    def __init__(self, v: T) -> None:
        self.v = v
        self.ints = []
        self.pairs = [(1, v)]

    def wrap(self) -> Node[list[T]]:
        return Node[list[T]]([self.v])

    def same_depth(self, other: Node[list[T]]) -> bool:
        return other.v == [self.v]

    def ones(self) -> Node[list[int]]:
        return Node[list[int]]([1])

    def last(self) -> T:
        return self.v


class Twos[T](Node[T]):
    @final
    def ones(self) -> Node[list[int]]:
        return Node[list[int]]([2])

    @final
    def last(self) -> T:
        return self.pairs[0][1]


def test_methods_at_a_larger_instantiation() -> None:
    node: Node[int] = Twos[int](7)
    assert node.wrap().v == [7]
    assert node.same_depth(Node[list[int]]([7]))
    assert node.ones().v == [2]
    assert node.last() == 7


class Converter[K](ABC):
    @abstractmethod
    def convert[U](self, k: K, u: U) -> U: ...

    def pair[U, W](self, u: U, w: W) -> tuple[U, W]:
        return (u, w)


class Keeping(Converter[int]):
    seen: int = 0

    def convert[U](self, k: int, u: U) -> U:
        self.seen += k
        return u


class Doubling(Keeping):
    def convert[V](self, k: int, u: V) -> V:
        self.seen += 2 * k
        return u

    def pair[A, B](self, u: A, w: B) -> tuple[A, B]:
        self.seen += 100
        return (u, w)


class Unrelated:
    def convert[U](self, k: int, u: U) -> U:
        return u


def through(c: Converter[int]) -> str:
    return f"{c.convert(1, 2)} {c.convert(2, 'a')} {c.pair(1, 'b')}"


def test_generic_methods_dispatch() -> None:
    keeping = Keeping()
    doubling = Doubling()
    assert through(keeping) == "2 a (1, 'b')"
    assert through(doubling) == "2 a (1, 'b')"
    assert (keeping.seen, doubling.seen) == (3, 106)
    assert Unrelated().convert(1, 2.5) == 2.5


class Concrete:
    def echo[U](self, u: U) -> U:
        return u


class Loud(Concrete):
    n: int = 0

    def echo[U](self, u: U) -> U:
        self.n += 1
        return u


class Echoing:
    def echo[U](self, u: U) -> U:
        return u


def test_generic_method_over_a_concrete_one() -> None:
    assert Echoing().echo(3) == 3
    loud = Loud()
    base: Concrete = loud
    assert (base.echo(1), base.echo("a"), Concrete().echo(2)) == (1, "a", 2)
    assert loud.n == 2


class Taking:
    def call(self, a: int, /, **rest: int) -> int:
        return a + len(rest)

    def named(self, *, c: int, d: int) -> int:
        return c - d


class TakingMore(Taking):
    def call(self, a: int, z: int = 10, /, **rest: int) -> int:
        return a + z + len(rest)

    def named(self, c: int, d: int = 2) -> int:
        return c * d


def test_overrides_with_more_parameters() -> None:
    x: Taking = TakingMore()
    assert x.call(1, z=5) == 12
    assert x.named(c=3, d=4) == 12
    assert Taking().named(c=3, d=4) == -1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_truth_a_subclass_redefines, test_truth_a_subclass_redefines.__name__)
    registry.add_test_method(test_private_statics_of_two_bases, test_private_statics_of_two_bases.__name__)
    registry.add_test_method(test_methods_at_a_larger_instantiation, test_methods_at_a_larger_instantiation.__name__)
    registry.add_test_method(test_generic_methods_dispatch, test_generic_methods_dispatch.__name__)
    registry.add_test_method(test_generic_method_over_a_concrete_one, test_generic_method_over_a_concrete_one.__name__)
    registry.add_test_method(test_overrides_with_more_parameters, test_overrides_with_more_parameters.__name__)
