# natpy-test: kind=case expect=run
# summary: a generator of a subclass, or of ints, wherever an iterator of the base or of floats is asked for: `+=`, returned,
#   stored, passed, in a tuple, a display and a conditional; and lambdas that return a generator
# exercises: 03-semantics/generic-variance.md, 03-semantics/control-flow.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import is_dataclass, dataclass

from test_registry import ITestRegistry


@dataclass
class Animal:
    n: int


class Dog(Animal):
    pass


def dogs(n: int) -> Iterator[Dog]:
    for i in range(n):
        yield Dog(i)


def animals(n: int) -> Iterator[Animal]:
    for i in range(n):
        yield Animal(i)


def ints(n: int) -> Iterator[int]:
    yield from range(n)


def things() -> Iterator[object]:
    yield 1
    yield "s"


def total(xs: Iterable[Animal] | None) -> int:
    return -1 if xs is None else sum(a.n for a in xs)


def count(xs: Iterator[object]) -> int:
    return len(list(xs))


def test_added_in_place() -> None:
    herd = [Animal(1)]
    herd += dogs(3)
    floats = [1.5]
    floats += ints(3)
    held: list[object] = ["x"]
    held += ints(2)
    maybe: list[int | None] = [None]
    maybe += ints(2)
    print(total(herd), sum(floats), len(held), maybe)


def plain(c: bool) -> Iterator[Animal]:
    if c:
        return dogs(4)
    return animals(3)


def chosen(c: bool) -> Iterator[Animal]:
    return dogs(4) if c else animals(3)


def nullable(c: bool) -> Iterator[Animal] | None:
    if c:
        return dogs(4)
    return None


def iterable(c: bool) -> Iterable[Animal] | None:
    return dogs(4) if c else None


def test_returned() -> None:
    for c in (True, False):
        print(total(plain(c)), total(chosen(c)), total(nullable(c)), total(iterable(c)))


class Holder:
    xs: Iterable[Animal] | None

    def __init__(self) -> None:
        self.xs = None


def test_stored_and_passed() -> None:
    print(total(dogs(3)), total(xs=dogs(2)), count(ints(3)))
    h = Holder()
    h.xs = dogs(3)
    pair: tuple[Iterable[Animal] | None, int] = (dogs(4), 1)
    f: Callable[[int], Iterable[Animal] | None] = lambda n: dogs(n)
    local: Iterator[Animal] | None = dogs(5)
    local = dogs(2) if total(h.xs) == 3 else None
    print(total(pair[0]), total(f(3)), total(local))
    many: list[Iterable[Animal]] = [dogs(2), animals(3)]
    named: dict[str, Iterable[Animal] | None] = {"a": dogs(3), "b": None}
    print([total(m) for m in many], total(named["a"]), total(named["b"]))


def test_displays_of_generators(c: bool = True) -> None:
    held: list[object] = [things(), ints(1), ints(2) if c else things()]
    mixed = [things(), ints(1)]
    alone: object = things()
    print(len(held), len(mixed), alone is not None, None in mixed)


def test_lambdas() -> None:
    k = lambda n: ints(n)
    f = lambda: ints(2)
    several = [lambda: ints(1), lambda: ints(3)]
    print(list(k(2)), sum(k(4)), list(f()), [x + 1 for x in f()], [sum(g()) for g in several])
    for x in k(2):
        print(x)


def test_list_targets() -> None:
    [a, *b] = [1, 2, 3]
    [c, [d, e]] = 1, (2, 3)
    for [p, *q] in [[1, 2], [3, 4, 5]]:
        print(p, q)
    print(a, b, c, d, e, is_dataclass(Animal), is_dataclass(Animal(1)), is_dataclass(Holder))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_added_in_place, test_added_in_place.__name__)
    registry.add_test_method(test_returned, test_returned.__name__)
    registry.add_test_method(test_stored_and_passed, test_stored_and_passed.__name__)
    registry.add_test_method(test_displays_of_generators, test_displays_of_generators.__name__)
    registry.add_test_method(test_lambdas, test_lambdas.__name__)
    registry.add_test_method(test_list_targets, test_list_targets.__name__)
