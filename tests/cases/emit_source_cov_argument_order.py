# natpy-test: kind=case expect=run
# summary: `sum`, `min`, `max` and `next` over a generator expression evaluate the outer iterable and call its
#   `__iter__`, then the start, key or default, then the items, and keep what they read; over a list display, the items
#   first
# exercises: 03-semantics/control-flow.md
from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from natpy import value_type
from dataclasses import dataclass
from test_registry import ITestRegistry

LOG: list[str] = []


def note(*items: object | None) -> None:
    LOG.append(" ".join([str(x) for x in items]))


def taken() -> str:
    text = "; ".join(LOG)
    LOG.clear()
    return text


def say(s: str, v: int) -> int:
    note(s)
    return v


class Bag:
    items: list[int]
    table: dict[str, int]
    n: int
    log: list[str]

    def __init__(self) -> None:
        self.items = [1, 2, 3]
        self.table = {"a": 5}
        self.n = 3
        self.log = []

    def drain(self) -> int:
        self.items = []
        self.table = {}
        self.n = 0
        return 100

    def bump(self) -> int:
        self.n += 1
        return self.n

    def grow(self) -> int:
        self.items.append(50)
        return 1


class Loud:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __iter__(self) -> Iterator[int]:
        note("iter", self.name)
        return iter([1, 2])


class LoudGen:
    def __iter__(self) -> Iterator[int]:
        note("gen body")
        yield 4


def over(xs: Iterable[int]) -> int:
    return sum((x for x in xs), say("start", 1))


def holding() -> None:
    note(sum((x for x in Bag().items), Bag().drain()))
    b = Bag()
    note(sum((x for x in b.items), b.drain()))
    b = Bag()
    note(max((x for x in b.items), default=b.drain()))
    b = Bag()
    note(min((x for x in b.items), default=b.drain()))
    b = Bag()
    note(next((x for x in b.items), b.drain()))
    b = Bag()
    note(sum((i * x for i, x in enumerate(b.items)), b.drain()))
    b = Bag()
    note(sum((i * x for i, x in enumerate(b.items, b.n)), b.drain()))
    b = Bag()
    note(sum((x * y for x, y in zip(b.items, b.items)), b.drain()))
    b = Bag()
    note(sum((x for x in reversed(b.items)), b.drain()))
    b = Bag()
    note(sum((x for x in range(b.n)), b.drain()))
    b = Bag()
    note(sum((x for x in range(len(b.items))), b.drain()))
    b = Bag()
    note(sum((x for x in range(b.n, b.bump() + b.bump())), 0), b.n)
    b = Bag()
    note(sum((x for x in range(b.n, b.bump() + b.bump())), b.drain()))
    b = Bag()
    note(sum((v for v in b.table.values()), b.drain()))
    b = Bag()
    note(sum((len(k) for k in b.table), b.drain()))
    b = Bag()
    note(sum((x for x in b.items), b.grow()))
    b = Bag()
    note(sum((x + y for x in b.items for y in b.items), b.drain()))
    b = Bag()
    note(sum((b.bump() for x in b.items), b.n))
    b = Bag()
    note(max((b.bump() for x in b.items), key=lambda q: -q, default=b.n))


def rebinding() -> None:
    xs = [1, 2, 3]
    note(sum((x for x in xs), len(xs := [9])), xs)
    n = 4
    note(sum((x for x in range(n)), (n := 50)), n)
    note(max((x for x in range(n)), default=(n := 2)), n)
    note(next((x for x in xs), len(xs := [7, 8])), xs)
    note(sum((x * n for x in xs), (n := 10)))


def iterating() -> None:
    k = Loud("k")
    note(sum((x for x in k), say("start", 1)))
    note(sum((x for x in Loud("t")), say("start", 1)))
    note(max((x for x in k), default=say("default", 1)))
    note(next((x for x in k), say("default", 1)))
    note(sum((x for x in LoudGen()), say("start", 1)))
    note(over(k), over([1, 2]), over({1: 2}), over((3, 4)))
    note(sum((x for x in iter(k)), say("start", 1)))
    note(max((x for x in k), key=lambda q: -q, default=say("default", 1)))


def neg(x: int) -> int:
    return -x


def mk() -> Callable[[int], int]:
    note("mk")
    return neg


def keyed() -> None:
    note(max((say("item", x) for x in [1, 2]), key=lambda q: -q, default=say("default", 1)))
    note(min((say("item", x) for x in range(say("n", 2))), key=neg, default=say("default", 1)))
    note(max((say("item", x) for x in [1, 2]), key=mk(), default=say("default", 1)))
    note(max((say("item", x) for x in [1, 2]), key=mk()))
    note(max((say("item", x) for x in [1, 2]), default=say("default", 1), key=mk()))
    b = Bag()
    note(max((x for x in b.items), key=lambda q: -q, default=b.drain()))
    note(sum((x + 0.5 for x in [say("item", 1)]), say("start", 1)))
    note(max((str(say("item", x)) for x in [1]), default="d" + str(say("default", 3))))


@value_type
@dataclass
class Pair:
    a: int
    b: int

    def __iter__(self) -> Iterator[int]:
        note("pair iter")
        return iter([self.a, self.b])


class Self:
    def __iter__(self) -> Iterator[int]:
        note("self iter")
        return iter([5, 6])

    def total(self) -> int:
        return sum((x for x in self), say("start", 1))


class Word:
    text: str

    def __init__(self, text: str) -> None:
        self.text = text

    def __lt__(self, o: Word) -> bool:
        return self.text < o.text


def displays() -> None:
    note(sum([say("item", x) for x in range(say("n", 2))], say("start", 1)))
    note(max([say("item", x) for x in range(2)], default=say("default", 1)))
    b = Bag()
    note(max([b.bump() for x in b.items], default=b.n))
    note(sum((x for x in (say("inner", y) for y in range(say("n", 2)))), say("start", 1)))
    k = 7
    note(sum((x for x in range(say("n", 2))), k), max((x for x in range(say("n", 0))), default=k))


def quiet() -> None:
    note("quiet")


def taking() -> None:
    p = Pair(1, 2)
    note(sum((x for x in p), say("start", 1)), Self().total())
    note(max((w for w in [Word("a"), Word("c"), Word("b")]), default=Word("z" + str(say("d", 1)))).text)
    note(max((w for w in [Word("a")] if w.text > "k"), default=Word("z" + str(say("d", 1)))).text)
    fallback = "none"
    note(min((str(x) for x in range(0)), default=fallback), min((str(x) for x in range(2)), default=fallback), fallback)
    note(next((x for x in [1, 2] if x > 5), quiet()) is None)


@value_type
@dataclass
class VG:
    a: int

    def __iter__(self) -> Iterator[int]:
        yield self.a
        yield 2


class RG:
    def __iter__(self) -> Iterator[int]:
        note("body")
        yield 1


def sources() -> None:
    note(sum((x for x in VG(4)), say("s", 1)), sum((x for x in RG()), say("s", 1)))
    v = VG(5)
    r = RG()
    note(sum((x for x in v), say("s", 1)), sum((x for x in r), say("s", 1)))
    note(sum((x for x in r), 1), sum(x for x in VG(4)))
    t = (3, 4)
    note(sum((x for x in t), say("s", 1)), sum((x for x in (say("s", 7), say("s", 8))), say("s", 1)))
    d: int | None = 5 if say("s", 1) == 1 else None
    note(max((x for x in [1, 2]), default=d), max((x for x in range(0)), default=d))
    note(max((x for x in range(say("s", 0))), default=d))
    e: int | None = say("s", 6) if say("s", 1) == 1 else None
    note(max((x for x in range(0)), default=e))
    xs: list[int | None] = [1, 2]
    note(str(max((x for x in xs), default=1)))


def test_holding() -> None:
    LOG.clear()
    holding()
    assert taken() == (
        "106; 106; 3; 1; 1; 108; 126; 114; 106; 103; 103; 33 5; 133; 105; 101; 57; 100; 18; 4"
    )


def test_rebinding() -> None:
    LOG.clear()
    rebinding()
    assert taken() == (
        "7 [9]; 56 50; 49 2; 9 [7, 8]; 160"
    )


def test_iterating() -> None:
    LOG.clear()
    iterating()
    assert taken() == (
        "iter k; start; 4; iter t; start; 4; iter k; default; 2; iter k; default; 1; start; gen body; 5; "
        "iter k; start; start; start; start; 4 4 2 8; iter k; start; 4; iter k; default; 1"
    )


def test_keyed() -> None:
    LOG.clear()
    keyed()
    assert taken() == (
        "default; item; item; 1; n; default; item; item; 1; mk; default; item; item; 1; mk; item; item; 1; "
        "default; mk; item; item; 1; 1; item; start; 2.5; default; item; 1"
    )


def test_displays() -> None:
    LOG.clear()
    displays()
    assert taken() == (
        "n; item; item; start; 2; item; item; default; 1; 6; n; start; inner; inner; 2; n; n; 8 7"
    )


def test_taking() -> None:
    LOG.clear()
    taking()
    assert taken() == (
        "pair iter; start; self iter; start; 4 12; d; c; d; z1; none 0 none; quiet; True"
    )


def test_sources() -> None:
    LOG.clear()
    sources()
    assert taken() == (
        "s; s; body; 7 2; s; s; body; 8 2; body; 2 6; s; s; s; s; 8 16; s; 2 5; s; 5; s; s; 6; 2"
    )


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_holding, test_holding.__name__)
    registry.add_test_method(test_rebinding, test_rebinding.__name__)
    registry.add_test_method(test_iterating, test_iterating.__name__)
    registry.add_test_method(test_keyed, test_keyed.__name__)
    registry.add_test_method(test_displays, test_displays.__name__)
    registry.add_test_method(test_taking, test_taking.__name__)
    registry.add_test_method(test_sources, test_sources.__name__)
