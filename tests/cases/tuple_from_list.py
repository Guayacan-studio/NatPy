# natpy-test: kind=case expect=run
# summary: `tuple(xs)` of a list takes the list's storage when nothing else holds the list (tuple.md §6), and that is
#   never observable: a list still reachable -- by a later read, an alias, a field, a closure, an iterator, a parameter's
#   caller, a `finally` -- keeps its items and the tuple keeps its own, and an item's `__del__` runs once, not before its
#   last use. `list(xs)`, `sorted(xs)` and `xs.extend(ys)` follow the same rule (collections.md §4).
from __future__ import annotations
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from test_registry import ITestRegistry
from natpy import __emit_cpp__


class Item:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@dataclass(frozen=True)
class Point:
    x: int
    y: float


def boxed(n: int) -> tuple[object, ...]:
    result: list[object] = []
    for i in range(n):
        result.append(i if i % 2 == 0 else str(i))
    return tuple(result)


def strings(n: int) -> tuple[str, ...]:
    out: list[str] = []
    for i in range(n):
        out.append("s" + str(i))
    return tuple(out)


def shrunk() -> tuple[int, ...]:
    out = list(range(1000))
    del out[3:]
    return tuple(out)


def emptied() -> tuple[int, ...]:
    out = list(range(1000))
    out.clear()
    return tuple(out)


def test_a_list_given_up() -> None:
    assert boxed(5) == (0, "1", 2, "3", 4)
    assert boxed(0) == ()
    assert strings(3) == ("s0", "s1", "s2")
    assert strings(3) + ("x",) == ("s0", "s1", "s2", "x")
    assert shrunk() == (0, 1, 2) and hash(shrunk()) == hash((0, 1, 2))
    assert emptied() == () and len(emptied()) == 0
    flags = [True, False, True]
    assert tuple(flags) == (True, False, True)
    points = [Point(1, 2.0), Point(3, 4.0)]
    kept = tuple(points)
    assert kept[1].y == 4.0 and len(kept) == 2


def test_a_temporary_list() -> None:
    xs = [3, 1, 2]
    assert tuple(sorted(xs)) == (1, 2, 3)
    assert tuple([x + 1 for x in xs]) == (4, 2, 3)
    assert tuple([5, 6]) == (5, 6)
    assert tuple(xs[1:]) == (1, 2)
    assert tuple("a b".split()) == ("a", "b")
    rows = [tuple([x * k for x in xs]) for k in range(3)]
    assert rows == [(0, 0, 0), (3, 1, 2), (6, 2, 4)]
    either = tuple([x for x in xs if x > 1]) if len(xs) > 2 else tuple([x for x in xs])
    assert either == (3, 2)
    assert xs == [3, 1, 2]


def test_a_list_read_again() -> None:
    xs = [1, 2]
    a = tuple(xs)
    xs.append(3)
    b = tuple(xs)
    xs[0] = 9
    assert a == (1, 2) and b == (1, 2, 3) and xs == [9, 2, 3]
    snapshots: list[tuple[int, ...]] = []
    grow: list[int] = []
    for i in range(4):
        grow.append(i)
        snapshots.append(tuple(grow))
    assert snapshots == [(0,), (0, 1), (0, 1, 2), (0, 1, 2, 3)]


def aliased(into: list[list[str]]) -> tuple[str, ...]:
    xs = ["a", "b"]
    into.append(xs)
    return tuple(xs)


def alias_read_later() -> tuple[tuple[str, ...], list[str]]:
    xs = ["a", "b"]
    ys = xs
    t = tuple(xs)
    ys.append("c")
    return t, ys


def captured() -> tuple[tuple[str, ...], Callable[[], int]]:
    xs = ["a", "b"]
    size = lambda: len(xs)
    return tuple(xs), size


def iterated() -> tuple[tuple[int, ...], Iterator[int]]:
    xs = [1, 2, 3]
    it = iter(xs)
    next(it)
    t = tuple(xs)
    return t, it


def of_parameter(xs: list[object]) -> tuple[object, ...]:
    return tuple(xs)


def read_in_finally(log: list[int]) -> tuple[object, ...]:
    xs: list[object] = [1, 2]
    try:
        return tuple(xs)
    finally:
        log.append(len(xs))


class Holder:
    items: list[Item]

    def __init__(self) -> None:
        self.items = [Item(1), Item(2)]

    def frozen(self) -> tuple[Item, ...]:
        return tuple(self.items)

    def frozen_through_local(self) -> tuple[Item, ...]:
        items = self.items
        return tuple(items)


def test_a_list_something_else_holds() -> None:
    into: list[list[str]] = []
    t = aliased(into)
    into[0].append("c")
    assert t == ("a", "b") and into == [["a", "b", "c"]]
    t2, ys = alias_read_later()
    assert t2 == ("a", "b") and ys == ["a", "b", "c"]
    t3, size = captured()
    assert t3 == ("a", "b") and size() == 2
    t4, it = iterated()
    assert t4 == (1, 2, 3) and list(it) == [2, 3]
    mine: list[object] = ["m", 1]
    t5 = of_parameter(mine)
    mine.append(2)
    assert t5 == ("m", 1) and len(mine) == 3
    assert of_parameter(["m", 1]) == ("m", 1)
    log: list[int] = []
    assert read_in_finally(log) == (1, 2) and log == [2]
    h = Holder()
    a = h.frozen()
    b = h.frozen_through_local()
    h.items.append(Item(3))
    assert len(a) == 2 and len(b) == 2 and len(h.items) == 3 and a[0] is h.items[0]


_events: list[str] = []


class Loud:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    def __del__(self) -> None:
        _events.append("del " + self.name)


def _force_collect() -> None:
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    sgcl::collector::force_collect(true);\n#endif")


def louds() -> tuple[Loud, ...]:
    xs = [Loud("a"), Loud("b")]
    return tuple(xs)


def use_louds() -> int:
    kept = louds()
    _events.append("returned")
    return len(kept)


def drop_the_tuple_first() -> None:
    xs = [Loud("c")]
    t = tuple(xs)
    assert t[0].name == "c" and "del c" not in _events
    t = ()
    _events.append("tuple dropped")


def test_items_die_once_after_their_last_use() -> None:
    _events.clear()
    assert use_louds() == 2
    _force_collect()
    assert _events[0] == "returned" and sorted(_events[1:]) == ["del a", "del b"]
    _events.clear()
    drop_the_tuple_first()
    _force_collect()
    # The list's and the tuple's last uses are behind: `c` may die before or after the marker.
    assert sorted(_events) == ["del c", "tuple dropped"]


def lists() -> tuple[list[str], list[str], list[str]]:
    xs = ["b", "a"]
    kept = list(xs)
    xs.append("c")
    given = ["e", "d"]
    ordered = sorted(given)
    alias = ordered
    copied = list(ordered)
    alias.append("f")
    return kept, copied, list(xs)


def test_a_list_of_a_list() -> None:
    assert lists() == (["b", "a"], ["d", "e"], ["b", "a", "c"])
    assert list(sorted([3, 1, 2])) == [1, 2, 3]
    grown = list(range(1000))
    del grown[2:]
    small = list(grown)
    small.append(5)
    assert small == [0, 1, 5]
    xs = [1]
    ys = [2, 3]
    xs.extend(ys)
    xs.extend(xs)
    ys.append(4)
    assert xs == [1, 2, 3, 1, 2, 3] and ys == [2, 3, 4]
    flags = [True, False]
    more = list(flags)
    more += flags
    flags.append(True)
    assert more == [True, False, True, False] and len(flags) == 3
    h = Holder()
    mine = list(h.items)
    mine.append(Item(9))
    assert len(h.items) == 2 and mine[0] is h.items[0]


def tuple_of(xs: list[int]) -> tuple[int, ...]:
    return tuple(xs)


def shadowed() -> list[int]:
    def tuple(xs: list[int]) -> list[int]:
        xs.append(7)
        return xs
    ys = [1]
    return tuple(ys)


def test_a_function_named_tuple() -> None:
    assert shadowed() == [1, 7] and tuple_of([1]) == (1,)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_a_list_given_up, test_a_list_given_up.__name__)
    registry.add_test_method(test_a_temporary_list, test_a_temporary_list.__name__)
    registry.add_test_method(test_a_list_read_again, test_a_list_read_again.__name__)
    registry.add_test_method(test_a_list_something_else_holds, test_a_list_something_else_holds.__name__)
    registry.add_test_method(test_items_die_once_after_their_last_use, test_items_die_once_after_their_last_use.__name__)
    registry.add_test_method(test_a_list_of_a_list, test_a_list_of_a_list.__name__)
    registry.add_test_method(test_a_function_named_tuple, test_a_function_named_tuple.__name__)
