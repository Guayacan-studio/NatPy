# natpy-test: kind=case expect=run
# summary: generic classes as commonly written: self as an iterable of its own T, constructors filled from the slot or
#   with a gap, static methods with parameters of their own, a type parameter named like a class, bound methods,
#   replace() and linked structures
# exercises: 01-type-system/generics.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, replace

from test_registry import ITestRegistry


class Bag[T]:
    xs: list[T]

    def __init__(self, xs: list[T]) -> None:
        self.xs = xs

    def __iter__(self) -> Iterator[T]:
        for x in self.xs:
            yield x

    def at(self, k: int) -> T:
        for i, x in enumerate(self):
            if i == k:
                return x
        raise IndexError(k)

    def last(self) -> T:
        ys = list(self)
        return ys[-1]

    def pairs(self) -> list[tuple[T, T]]:
        return list(zip(self, self))


def test_self_is_an_iterable_of_t() -> None:
    b = Bag([4, 5])
    assert b.at(1) == 5 and b.last() == 5 and b.pairs() == [(4, 4), (5, 5)]


class Link[T]:
    v: T
    next: Link[T] | None

    def __init__(self, v: T, nxt: Link[T] | None = None) -> None:
        self.v = v
        self.next = nxt


class Chain[T]:
    head: Link[T] | None

    def __init__(self) -> None:
        self.head = None

    def reverse(self) -> None:
        cur, prev = self.head, None
        while cur:
            cur.next, prev, cur = prev, cur, cur.next
        self.head = prev


def test_linked_structure() -> None:
    c = Chain[int]()
    c.head = Link(1, Link(2))
    c.reverse()
    assert c.head is not None and c.head.v == 2
    assert c.head.next is not None and c.head.next.v == 1


class Multi[K, X]:
    d: dict[K, set[X]]

    def __init__(self, pairs: Iterable[tuple[K, X]] = ()) -> None:
        self.d = {}
        for k, x in pairs:
            self.d.setdefault(k, set()).add(x)

    def inverse(self) -> Multi[X, K]:
        return Multi((x, k) for k, xs in self.d.items() for x in xs)


def test_built_from_a_generator() -> None:
    m = Multi([("a", 1), ("b", 1), ("a", 2)])
    assert sorted(m.inverse().d[1]) == ["a", "b"]


class Result[T]:
    v: T | None
    e: str

    def __init__(self, v: T | None = None, e: str = "") -> None:
        self.v = v
        self.e = e

    @staticmethod
    def of[Q](f: Callable[[], Q]) -> Result[Q]:
        try:
            return Result[Q](f())
        except ValueError as ex:
            return Result[Q](e=str(ex))

    @classmethod
    def next_code(cls, n: int) -> int:
        return n + 1


def test_static_methods_and_gaps() -> None:
    assert Result.of(lambda: int("12")).v == 12
    bad = Result.of(lambda: int("x"))
    assert bad.v is None and bad.e != ""
    assert Result[int](e="x").v is None and Result[str](e="x").v is None
    assert Result.next_code(1) == 2 and Result[int].next_code(2) == 3 and Result[str].of(lambda: 4).v == 4


class Node[P]:
    parent: P | None
    n: int

    def __init__(self, parent: P | None = None, *children: int) -> None:
        self.parent = parent
        self.n = len(children)


def test_default_before_varargs() -> None:
    assert Node[str]("a", 1, 2).n == 2 and Node[str]().parent is None


class V:
    n: int = 0


def invert[K, V](m: Mapping[K, V]) -> dict[V, K]:
    return {v: k for k, v in m.items()}


class Cell[V]:
    v: V

    def __init__(self, v: V) -> None:
        self.v = v

    def on(self, f: Callable[[V], None]) -> None:
        f(self.v)


def feed(f: Callable[[int], None]) -> None:
    f(1)


def test_type_parameter_hides_a_class() -> None:
    assert Cell(4).v == 4 and invert({"a": 1, "b": 2})[2] == "b" and V().n == 0


def test_bound_methods() -> None:
    seen: list[int] = []
    feed(seen.append)
    Cell(5).on(seen.append)
    assert seen == [1, 5]


@dataclass
class Pair[T]:
    a: T
    b: int = 0


def test_replace() -> None:
    p = replace(Pair("x"), b=3)
    assert p.a == "x" and p.b == 3


def lists() -> Iterator[list[int]]:
    yield [2]
    yield [1]


def tuples() -> Iterator[tuple[int, ...]]:
    yield (1, 2)


def test_generators_of_containers() -> None:
    assert list(lists()) == [[2], [1]] and sorted(lists()) == [[1], [2]] and list(tuples()) == [(1, 2)]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_self_is_an_iterable_of_t, test_self_is_an_iterable_of_t.__name__)
    registry.add_test_method(test_linked_structure, test_linked_structure.__name__)
    registry.add_test_method(test_built_from_a_generator, test_built_from_a_generator.__name__)
    registry.add_test_method(test_static_methods_and_gaps, test_static_methods_and_gaps.__name__)
    registry.add_test_method(test_default_before_varargs, test_default_before_varargs.__name__)
    registry.add_test_method(test_type_parameter_hides_a_class, test_type_parameter_hides_a_class.__name__)
    registry.add_test_method(test_bound_methods, test_bound_methods.__name__)
    registry.add_test_method(test_replace, test_replace.__name__)
    registry.add_test_method(test_generators_of_containers, test_generators_of_containers.__name__)
