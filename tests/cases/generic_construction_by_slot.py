# natpy-test: kind=case expect=run
# summary: a generic class constructed at the type arguments of the slot it flows into (a lambda argument, a subclass
#   argument by keyword), and keyword-only lambdas whose types name the callee's type parameters
# exercises: 01-type-system/generics.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from test_registry import ITestRegistry


class Animal:
    name: str = "x"


class Dog(Animal):
    pass


class Box[A: Animal]:
    a: A | None
    n: int

    def __init__(self, n: int = 0, a: A | None = None) -> None:
        self.n, self.a = n, a


class Heap[T]:
    less: Callable[[T, T], bool]
    items: list[T]

    def __init__(self, less: Callable[[T, T], bool], items: list[T] | None = None) -> None:
        self.less = less
        self.items = items if items is not None else []


@dataclass
class Step[T]:
    v: T
    f: Callable[[T], T]


class Keyed[T]:
    f: Callable[[T], int]

    def __init__(self, *, f: Callable[[T], int]) -> None:
        self.f = f


class Holder:
    h: Heap[int]
    b: Box[Animal]

    def __init__(self) -> None:
        self.h = Heap(lambda a, b: a < b)
        self.b = Box(a=Dog())


def by_length() -> Heap[str]:
    return Heap(lambda a, b: len(a) < len(b))


def both(h: Heap[int], b: Box[Animal]) -> bool:
    return h.less(1, 2) and b.a is not None


def test_construction_at_the_slot() -> None:
    d = Dog()
    b: Box[Animal] = Box(a=d)
    c: Box[Animal]
    c = Box(3, d)
    assert b.n == 0 and b.a is d and c.a is d and c.n == 3
    h: Heap[tuple[float, int]] = Heap(lambda a, b: a[0] < b[0])
    h.items.append((1.0, 2))
    assert h.less((1.0, 2), (2.0, 1)) and len(h.items) == 1
    u = Holder()
    assert not u.h.less(2, 1) and u.b.a is not None and by_length().less("a", "bb")
    assert both(Heap(lambda a, b: a < b), Box(3, Dog())) and both(h=Heap(lambda a, b: a < b), b=Box(a=Dog()))
    s: Step[int] = Step(3, lambda q: q + 1)
    k: Keyed[str] = Keyed(f=lambda s: len(s))
    assert s.f(s.v) == 4 and k.f("abc") == 3
    hs: list[Heap[int]] = [Heap(lambda a, b: a > b)]
    assert hs[0].less(2, 1) and Heap(lambda a, b: a < b, [1, 2]).less(1, 2)


def bisect_by[T](a: Sequence[T], x: float, *, key: Callable[[T], float], lo: int = 0) -> int:
    i = lo
    while i < len(a) and key(a[i]) < x:
        i += 1
    return i


def grouped[T, K](xs: list[T], *, by: Callable[[T], K], default: T | None = None) -> dict[K, list[T]]:
    out: dict[K, list[T]] = {}
    for x in xs:
        k = by(x)
        if k not in out:
            out[k] = []
        out[k].append(x)
    return out


class Bag[T]:
    xs: list[T]

    def __init__(self, xs: list[T]) -> None:
        self.xs = xs

    def mapped[U](self, *, f: Callable[[T], U], n: int = 1) -> list[U]:
        return [f(x) for x in self.xs] * n

    @staticmethod
    def once[U](x: U, *, f: Callable[[U], U]) -> U:
        return f(x)


def double(x: int) -> int:
    return 2 * x


def test_generic_keyword_only_callables() -> None:
    assert bisect_by([("a", 1.0), ("b", 2.5)], 2.0, key=lambda t: t[1]) == 1
    assert bisect_by([1.0, 2.0], 1.5, key=float, lo=1) == 1
    assert grouped([1, 2, 3], by=lambda x: x % 2)[1] == [1, 3] and grouped(["a", "bb"], by=len)[2] == ["bb"]
    b = Bag([1, 2])
    assert b.mapped(f=lambda x: str(x), n=2) == ["1", "2", "1", "2"] and b.mapped(f=double) == [2, 4]
    assert Bag.once(3, f=lambda q: q + 1) == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_construction_at_the_slot, test_construction_at_the_slot.__name__)
    registry.add_test_method(test_generic_keyword_only_callables, test_generic_keyword_only_callables.__name__)
