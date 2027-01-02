# natpy-test: kind=case expect=run
# summary: sum/min/max/any/all of a list, which read its items without an iterator -- the first of equal items, nan and
#   signed zeros, an empty list, key= called once per item in order, and a __lt__, __bool__ or key that changes the list
#   while it is read; the same calls over a tuple, a range and a set beside them
# exercises: 05-stdlib/builtins.md
from __future__ import annotations

import math

from test_registry import ITestRegistry


class Card:
    rank: int
    name: str

    def __init__(self, rank: int, name: str) -> None:
        self.rank = rank
        self.name = name

    def __lt__(self, other: Card) -> bool:
        return self.rank < other.rank


class Keys:
    calls: list[str]
    xs: list[int]

    def __init__(self) -> None:
        self.calls = []
        self.xs = [5, 1, 4]

    def rank(self, c: Card) -> int:
        self.calls.append(c.name)
        return c.rank

    def initial(self, c: Card) -> str:
        return c.name

    def growing(self, x: int) -> int:
        if len(self.xs) < 6:
            self.xs.append(x + 10)
        return x

    def shrinking(self, x: int) -> int:
        if len(self.xs) > 2:
            self.xs.pop()
        return -x


class Grower:
    n: int
    home: list[Grower]

    def __init__(self, n: int, home: list[Grower]) -> None:
        self.n = n
        self.home = home

    def __lt__(self, other: Grower) -> bool:
        if len(self.home) < 7:
            self.home.append(Grower(self.n + 50, self.home))
        return self.n < other.n

    def __bool__(self) -> bool:
        if self.n == 2:
            del self.home[3:]
        return self.n > 0


def growers(ns: list[int]) -> list[Grower]:
    out: list[Grower] = []
    for n in ns:
        out.append(Grower(n, out))
    return out


def message(xs: list[int], most: bool) -> str:
    try:
        return str(max(xs) if most else min(xs))
    except ValueError as e:
        return str(e)


def test_numbers() -> None:
    xs = [(i * 7919) % 101 for i in range(200)]
    print(sum(xs), sum(xs, 5), min(xs), max(xs))
    assert min(xs) == min(set(xs)) and max(xs) == max(tuple(xs)) and sum(range(10)) == 45
    fs = [x / 8 for x in xs]
    print(sum(fs), sum(fs, 0.5), min(fs), max(fs))
    empty: list[int] = []
    no_floats: list[float] = []
    assert sum(empty) == 0 and sum(empty, 3) == 3 and sum(no_floats, 1.5) == 1.5
    print(message([4], True), message([4], False), message(empty, True), message(empty, False))
    assert max(empty, default=-1) == -1 and min(empty, default=-1) == -1 and max([2], default=-1) == 2
    flags = [False, True, False]
    assert max(flags) and not min(flags)


def test_nan_and_signed_zeros() -> None:
    nan = math.nan
    print(max([1.0, nan, 2.0]), max([nan, 1.0, 2.0]), min([1.0, nan, 0.5]), min([nan, 0.5]))
    for zeros in ([0.0, -0.0], [-0.0, 0.0]):
        print(max(zeros), min(zeros))
    minus = [-0.0]
    print(sum(minus), sum(minus, -0.0))


def test_the_first_of_equals() -> None:
    cards = [Card(3, "a"), Card(9, "b"), Card(1, "c"), Card(9, "d"), Card(1, "e")]
    assert max(cards).name == "b" and min(cards).name == "c"
    keys = Keys()
    assert max(cards, key=keys.rank).name == "b" and min(cards, key=keys.rank).name == "c"
    assert "".join(keys.calls) == "abcdeabcde"
    assert max(cards, key=keys.initial).name == "e" and min(cards, key=keys.initial).name == "a"
    words = ["pear", "fig", "kiwi", "apple"]
    assert max(words) == "pear" and min(words) == "apple" and min(words, key=len) == "fig"
    assert max([(1, "b"), (1, "c"), (0, "z")]) == (1, "c")


def test_a_list_changed_while_it_is_read() -> None:
    gs = growers([3, 1, 2])
    assert max(gs).n == 103 or len(gs) == 7
    print([g.n for g in gs])
    gs = growers([3, 1, 2])
    print(min(gs).n, [g.n for g in gs])

    keys = Keys()
    assert max(keys.xs, key=keys.growing) == 15
    print(keys.xs)
    print(max(keys.xs, key=keys.shrinking), keys.xs)
    gs = growers([-5, 2, 0, -1, 0])
    print(all(gs), len(gs))
    gs = growers([0, 0, -1, 2, 5])
    print(any(gs), len(gs))


def test_what_is_not_a_list() -> None:
    words = ("pear", "fig", "apple", "kiwi", "plum")
    assert min(words) == "apple" and max(words) == "plum"
    assert min(words, key=len) == "fig" and max(words, key=len) == "apple"
    assert min((w for w in words if len(w) == 4), key=lambda w: w[1]) == "pear"
    assert max((w for w in words if len(w) == 4), key=lambda w: w[1]) == "plum"


def test_any_and_all() -> None:
    zero = [0, 0, 0]
    some = [0, 3, 0]
    full = [1, 2, 3]
    empty: list[int] = []
    for xs in (zero, some, full, empty):
        print(any(xs), all(xs))
    assert any([0.0, math.nan]) and not all([1.0, -0.0])
    assert any([False, True]) and not any([False]) and all([True, True]) and not all([True, False])
    assert any(["", "a"]) and not any(["", ""]) and all(["a", "b"]) and not all(["a", ""])
    maybe: list[int | None] = [None, 0]
    assert not any(maybe)
    maybe.append(2)
    assert any(maybe) and not all(maybe)
    lists: list[list[int]] = [[], [1]]
    assert any(lists) and not all(lists)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_numbers, test_numbers.__name__)
    registry.add_test_method(test_nan_and_signed_zeros, test_nan_and_signed_zeros.__name__)
    registry.add_test_method(test_the_first_of_equals, test_the_first_of_equals.__name__)
    registry.add_test_method(test_a_list_changed_while_it_is_read, test_a_list_changed_while_it_is_read.__name__)
    registry.add_test_method(test_what_is_not_a_list, test_what_is_not_a_list.__name__)
    registry.add_test_method(test_any_and_all, test_any_and_all.__name__)
