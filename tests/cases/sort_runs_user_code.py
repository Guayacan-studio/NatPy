# natpy-test: kind=case expect=run
# summary: what a sort runs of the program's -- key= called once per item, in order, before any comparison; a key or a
#   __lt__ that raises leaves the list whole; one that reads the list finds it empty, and one that changes it makes the
#   sort raise; reverse=True keeps equal items in order; the same for list.sort, sorted() and the members of an enum
# exercises: 02-runtime-library/collections.md, 05-stdlib/builtins.md
from __future__ import annotations

from enum import Enum, IntEnum

from test_registry import ITestRegistry


class Item:
    rank: int
    name: str

    def __init__(self, rank: int, name: str) -> None:
        self.rank = rank
        self.name = name


class Keys:
    calls: list[str]

    def __init__(self) -> None:
        self.calls = []

    def rank(self, x: Item) -> int:
        self.calls.append(x.name)
        return x.rank

    def text(self, x: Item) -> str:
        self.calls.append(x.name)
        return str(x.rank)

    def pair(self, x: Item) -> tuple[int, str]:
        self.calls.append(x.name)
        return (x.rank, x.name)

    def member(self, c: Color) -> int:
        self.calls.append(c.name)
        return c.value % 2


class Nums:
    xs: list[int]
    seen: list[int]

    def __init__(self, xs: list[int]) -> None:
        self.xs = xs
        self.seen = []

    def watching(self, x: int) -> int:
        self.seen.append(len(self.xs))
        return x

    def growing(self, x: int) -> int:
        self.xs.append(50 + x)
        return x


class Fussy:
    n: int
    log: list[int]

    def __init__(self, n: int, log: list[int]) -> None:
        self.n = n
        self.log = log

    def __lt__(self, other: Fussy) -> bool:
        self.log.append(1)
        if self.n == 7 or other.n == 7:
            raise ValueError("seven")
        return self.n < other.n


class Meddler:
    n: int
    home: list[Meddler]
    seen: list[int]

    def __init__(self, n: int, home: list[Meddler], seen: list[int]) -> None:
        self.n = n
        self.home = home
        self.seen = seen

    def __lt__(self, other: Meddler) -> bool:
        self.seen.append(len(self.home))
        if self.n == 100 or other.n == 100:
            self.home.append(self)
        return self.n < other.n


class Color(Enum):
    RED = 3
    GREEN = 1
    BLUE = 2


class Level(IntEnum):
    LOW = 2
    HIGH = 9
    MID = 5


def items(n: int) -> list[Item]:
    return [Item((i * 7919) % 13, f"i{i}") for i in range(n)]


def names(xs: list[Item]) -> str:
    return " ".join([x.name for x in xs])


def test_key_is_called_once_per_item_in_order() -> None:
    for n in (0, 1, 2, 5, 150):
        keys = Keys()
        xs = items(n)
        before = [x.name for x in xs]
        ys = sorted(xs, key=keys.rank)
        assert keys.calls == before
        print(names(ys))
        zs = sorted(xs, key=keys.text, reverse=True)
        assert keys.calls == before * 2
        print(names(zs))
        xs.sort(key=keys.pair)
        assert keys.calls == before * 3
        print(names(xs))


def test_keys_of_every_kind() -> None:
    nums = [5, -3, 9, -9, 0, 3]
    nums.sort(key=abs)
    assert nums == [0, -3, 3, 5, 9, -9]
    nums.sort(key=abs, reverse=True)
    assert nums == [9, -9, 5, -3, 3, 0]
    nums.sort(key=lambda x: x / 2)
    assert nums == [-9, -3, 0, 3, 5, 9]
    nums.sort(key=lambda x: x % 2 == 0)
    assert nums == [-9, -3, 3, 5, 9, 0]
    flags = [True, False, True, False]
    flags.sort()
    assert flags == [False, False, True, True]
    flags.sort(key=lambda b: not b)
    assert flags == [True, True, False, False]
    words = ["pear", "fig", "apple", "kiwi"]
    words.sort()
    assert words == ["apple", "fig", "kiwi", "pear"]
    words.sort(reverse=True)
    assert words == ["pear", "kiwi", "fig", "apple"]
    words.sort(key=lambda w: w[-1])
    assert words == ["apple", "fig", "kiwi", "pear"]
    xs = items(6)
    xs.sort(key=lambda x: Item(x.rank, x.name).name)  # a key that nothing but the sort holds
    assert names(xs) == "i0 i1 i2 i3 i4 i5"


def test_a_key_that_raises_leaves_the_list_as_it_was() -> None:
    xs = items(9)
    before = names(xs)

    def picky(x: Item) -> int:
        if x.name == "i6":
            raise KeyError(x.name)
        return -x.rank

    try:
        xs.sort(key=picky)
        assert False
    except KeyError as e:
        print("raised", e)
    assert names(xs) == before
    xs.append(Item(0, "last"))
    assert len(xs) == 10


def test_a_comparison_that_raises_keeps_every_item() -> None:
    log: list[int] = []
    xs = [Fussy((i * 5) % 11, log) for i in range(11)]
    for reverse in (False, True):
        try:
            xs.sort(reverse=reverse)
            assert False
        except ValueError as e:
            assert str(e) == "seven"
        assert sum([x.n for x in xs]) == 55
        try:
            xs.sort(key=lambda x: x, reverse=reverse)
            assert False
        except ValueError as e:
            assert str(e) == "seven"
        assert sum([x.n for x in xs]) == 55
    assert len(log) > 0
    xs = [x for x in xs if x.n != 7]
    xs.sort()
    assert [x.n for x in xs] == [0, 1, 2, 3, 4, 5, 6, 8, 9, 10]


def test_the_list_is_empty_while_it_is_sorted() -> None:
    nums = Nums([3, 1, 2])
    nums.xs.sort(key=nums.watching)
    assert nums.xs == [1, 2, 3] and nums.seen == [0, 0, 0]

    sizes: list[int] = []
    ms: list[Meddler] = []
    for n in (4, 2, 3, 1):
        ms.append(Meddler(n, ms, sizes))
    ms.sort()
    assert [m.n for m in ms] == [1, 2, 3, 4]
    assert len(sizes) > 0 and max(sizes) == 0


def test_a_list_changed_while_it_is_sorted() -> None:
    nums = Nums([3, 1, 2])
    try:
        nums.xs.sort(key=nums.growing)
        assert False
    except ValueError as e:
        assert str(e) == "list modified during sort"
    assert nums.xs == [1, 2, 3]

    sizes: list[int] = []
    ms: list[Meddler] = []
    for n in (4, 100, 3, 1):
        ms.append(Meddler(n, ms, sizes))
    try:
        ms.sort()
        assert False
    except ValueError as e:
        assert str(e) == "list modified during sort"
    assert [m.n for m in ms] == [1, 3, 4, 100]


def test_members_of_an_enum() -> None:
    keys = Keys()
    print([c.name for c in sorted(Color, key=keys.member)])
    print([c.name for c in sorted(Color, key=keys.member, reverse=True)])
    assert keys.calls == ["RED", "GREEN", "BLUE"] * 2
    print([c.name for c in sorted(Color, key=lambda c: c.name)])
    print([x.name for x in sorted(Level)], [x.name for x in sorted(Level, reverse=True)])


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_key_is_called_once_per_item_in_order, test_key_is_called_once_per_item_in_order.__name__
    )
    registry.add_test_method(test_keys_of_every_kind, test_keys_of_every_kind.__name__)
    registry.add_test_method(
        test_a_key_that_raises_leaves_the_list_as_it_was, test_a_key_that_raises_leaves_the_list_as_it_was.__name__
    )
    registry.add_test_method(
        test_a_comparison_that_raises_keeps_every_item, test_a_comparison_that_raises_keeps_every_item.__name__
    )
    registry.add_test_method(
        test_the_list_is_empty_while_it_is_sorted, test_the_list_is_empty_while_it_is_sorted.__name__
    )
    registry.add_test_method(
        test_a_list_changed_while_it_is_sorted, test_a_list_changed_while_it_is_sorted.__name__
    )
    registry.add_test_method(test_members_of_an_enum, test_members_of_an_enum.__name__)
