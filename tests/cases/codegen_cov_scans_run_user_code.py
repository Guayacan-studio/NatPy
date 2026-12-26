# natpy-test: kind=case expect=run
# summary: searching and comparing lists whose items' `__eq__` or `__lt__` clears, grows or rebinds the list being read, and a
#   `dict` built from a generator expression whose keys do so when hashed
# exercises: 02-runtime-library/collections.md
from __future__ import annotations

from collections.abc import Iterator

from test_registry import ITestRegistry

HELD: list[Item] = []


class Bag:
    xs: list[Item]
    mode: str
    left: int

    def __init__(self, mode: str) -> None:
        self.mode = mode
        self.left = 2
        self.xs = [Item(i, self) for i in range(5)]

    def disturb(self) -> None:
        if self.left == 0:
            return
        self.left -= 1
        if self.mode == "clear":
            self.xs.clear()
        elif self.mode == "rebind":
            self.xs = [Item(7, self)]
        elif self.mode == "grow":
            self.xs.extend([Item(20 + i % 3, self) for i in range(4000)])
        elif self.mode == "swap":
            for i in range(len(self.xs)):
                self.xs[i] = Item(30 + i, self)


class Item:
    k: int
    bag: Bag

    def __init__(self, k: int, bag: Bag) -> None:
        self.k = k
        self.bag = bag

    def __hash__(self) -> int:
        self.bag.disturb()
        return self.k

    def __eq__(self, other: object) -> bool:
        self.bag.disturb()
        return isinstance(other, Item) and other.k == self.k

    def __lt__(self, other: Item) -> bool:
        self.bag.disturb()
        return self.k < other.k


def index(b: Bag, x: Item) -> int:
    try:
        return b.xs.index(x)
    except ValueError:
        return -1


def remove(b: Bag, x: Item) -> int:
    try:
        b.xs.remove(x)
    except ValueError:
        return -1
    return len(b.xs)


MODES: list[str] = ["none", "clear", "rebind", "grow", "swap"]


def test_searches() -> None:
    for mode in MODES:
        quiet = Bag("none")
        for k in (3, 21, 99):
            x = Item(k, quiet)
            print(mode, k, x in Bag(mode).xs, x not in Bag(mode).xs, index(Bag(mode), x), Bag(mode).xs.count(x), remove(Bag(mode), x))


def test_comparisons() -> None:
    for mode in MODES:
        other = Bag("none").xs
        print(mode, Bag(mode).xs == other, Bag(mode).xs != other, other == Bag(mode).xs, Bag(mode).xs < other, other <= Bag(mode).xs)


def test_searches_for_an_item_of_the_list() -> None:
    for mode in MODES:
        b = Bag(mode)
        print(mode, b.xs[4] in b.xs, len(b.xs))
    HELD.clear()
    HELD.extend(Bag("none").xs)
    print(HELD[2] in HELD, HELD.index(HELD[3]), HELD.count(HELD[1]))


def test_dict_of_generated_pairs() -> None:
    for mode in MODES:
        b = Bag(mode)
        print(mode, sorted([k.k for k in dict((x, 1) for x in b.xs)])[:8])
    words = ["a", "b", "a"]
    print(sorted(dict((w, i) for i, w in enumerate(words)).items()), len(dict((i, w) for w in words for i in range(2))))


def test_mixed_items() -> None:
    held: list[object] = [1, (1, 2), "a"]
    print((1, 2) in held, held.index((1, 2)), held.count((2, 1)), [1, 2, 1].index(1, 1, 99), (1, 2) in [(2, 1), (1, 2)])


def test_plain_items() -> None:
    bits, words, maybe = [True, False], ["a", "b"], [1, None, 2]
    print(False in bits, bits.index(False), bits.count(True), "b" in words, words.index("b"), None in maybe, maybe.index(None))
    print([1, 2, 3].index(3, 1), [1, 2, 1].index(1, 1, 3), [1.5, 2.5] == [1.5, 2.5], ["a"] < ["b"], [True] == [True], [[1], [2]].index([2]))
    try:
        print([1, 2, 1].index(2, 2))
    except ValueError:
        print("absent")


def has[T](xs: list[T], x: T) -> bool:
    return x in xs


def test_none_among_nones() -> None:
    nones: list[None] = [None, None]
    empty: list[None] = []
    print(None in nones, None not in nones, None in empty, None in [None], has(nones, None), nones.count(None), nones.index(None))


class Plain:
    pass


def test_counts() -> None:
    p, q = Plain(), Plain()
    print([p, q, p].count(p), [p, q].index(q), [p].count(q), [[1], [2], [1]].count([1]), [b"a", b"b", b"a"].count(b"a"))
    print([[1], [2]] == [[1], [2]], [[1.5]] == [[2.5]], [b"a"] == [b"a"], [["a"], ["b"]].index(["b"]))


class Row:
    cells: list[int]

    def __init__(self, cells: list[int]) -> None:
        self.cells = cells
        self.view = iter(cells)

    def keys(self) -> Iterator[int]:
        return self.view

    view: Iterator[int]


def test_keys_of_a_class_that_is_no_dict() -> None:
    r = Row([1])
    print(r.keys() == r.keys(), r.keys() != Row([1]).keys())



def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_searches, test_searches.__name__)
    registry.add_test_method(test_comparisons, test_comparisons.__name__)
    registry.add_test_method(test_searches_for_an_item_of_the_list, test_searches_for_an_item_of_the_list.__name__)
    registry.add_test_method(test_dict_of_generated_pairs, test_dict_of_generated_pairs.__name__)
    registry.add_test_method(test_mixed_items, test_mixed_items.__name__)
    registry.add_test_method(test_plain_items, test_plain_items.__name__)
    registry.add_test_method(test_none_among_nones, test_none_among_nones.__name__)
    registry.add_test_method(test_counts, test_counts.__name__)
    registry.add_test_method(test_keys_of_a_class_that_is_no_dict, test_keys_of_a_class_that_is_no_dict.__name__)
