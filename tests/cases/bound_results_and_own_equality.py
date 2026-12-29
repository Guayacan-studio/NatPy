# natpy-test: kind=case expect=run
# summary: what a method or property found by its Protocol bound gives, converted to what the bound declares: boxed, upcast,
#   None-able, wider, through a variance view, or a generator as the iterator; an `Enum`'s own `__eq__` inside containers;
#   an ordering of tuples that asks `__eq__` first
# exercises: 01-type-system/generics.md §3, 01-type-system/value-vs-reference.md §7, 03-semantics/operators-dunders.md §8

from collections.abc import Iterable, Iterator, Sequence
from enum import Enum
from typing import Protocol

from test_registry import ITestRegistry


class Beast:
    def nm(self) -> str:
        return "b"


class Hound(Beast):
    def nm(self) -> str:
        return "h"


class Gives(Protocol):
    v: float
    w: object

    def thing(self) -> object: ...

    def beast(self) -> Beast | None: ...

    def same(self) -> Beast: ...

    def seq(self) -> Sequence[Beast]: ...

    def gen(self) -> Iterable[Beast]: ...

    def numbers(self) -> Iterator[int]: ...

    def pair(self) -> tuple[object, float]: ...

    def opt(self) -> int | None: ...

    def yes(self) -> bool: ...

    def size(self) -> float: ...

    @property
    def held(self) -> object: ...


class Giver:
    v: float
    w: object

    def __init__(self) -> None:
        self.v = 1.5
        self.w = 2

    def thing(self) -> int:
        return 1

    def beast(self) -> Hound:
        return Hound()

    def same(self) -> Beast:
        return Beast()

    def seq(self) -> list[Hound]:
        return [Hound()]

    def gen(self) -> Iterator[Hound]:
        yield Hound()

    def numbers(self) -> Iterator[int]:
        yield 3
        yield 4

    def pair(self) -> tuple[int, float]:
        return (1, 2.5)

    def opt(self) -> int:
        return 4

    def yes(self) -> bool:
        return True

    def size(self) -> int:
        return 3

    @property
    def held(self) -> int:
        return 5


def take[T: Gives](p: T) -> str:
    kept = p.thing()
    beast = p.beast()
    total = 0
    for n in p.numbers():
        total += n
    total += sum(p.numbers())
    names = [b.nm() for b in p.gen()] + [p.seq()[0].nm(), p.same().nm()]
    if beast is not None:
        names.append(beast.nm())
    o = p.opt()
    if o is not None:
        total += o
    objects: list[object] = [kept, p.held, p.w, p.thing()]
    floats = [p.size() / 2, p.size() * 2.5, p.v, p.pair()[1]]
    return f"{total} {names} {objects} {floats} {p.pair()[0]} {p.yes()}"


def test_results_as_the_bound_declares() -> None:
    assert take(Giver()) == "18 ['h', 'h', 'b', 'h'] [1, 5, 2, 1] [1.5, 7.5, 1.5, 2.5] 1 True"


class Loose(Enum):
    A = 1
    B = 2
    C = 3

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Loose) and self.value % 2 == other.value % 2

    def __hash__(self) -> int:
        return self.value % 2


class Typed(Enum):
    A = 1
    B = 2

    def __eq__(self, other: Typed) -> bool:
        return True


def test_enum_with_its_own_eq() -> None:
    xs = [Loose.A, Loose.B]
    assert Loose.A == Loose.C and Loose.A != Loose.B and Loose.C in xs and xs.count(Loose.C) == 1
    assert xs == [Loose.C, Loose.B] and xs != [Loose.B, Loose.B] and xs.index(Loose.C) == 0
    assert (Loose.A, 1) == (Loose.C, 1) and Loose.C in {Loose.A}
    xs.remove(Loose.C)
    assert len(xs) == 1 and [Typed.A] == [Typed.B]


class Ranked:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, other: object) -> bool:
        return True

    def __lt__(self, other: Ranked) -> bool:
        return self.n < other.n


def test_tuples_ask_eq_first() -> None:
    a = (Ranked(1), 5)
    b = (Ranked(2), 4)
    assert not a < b and b < a and not a <= b and a > b and a >= b and not b > a
    assert (1, "a") < (1, "b") and (2, 1.5) > (1, 9.5)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_results_as_the_bound_declares, test_results_as_the_bound_declares.__name__)
    registry.add_test_method(test_enum_with_its_own_eq, test_enum_with_its_own_eq.__name__)
    registry.add_test_method(test_tuples_ask_eq_first, test_tuples_ask_eq_first.__name__)
