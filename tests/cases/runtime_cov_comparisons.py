# natpy-test: kind=case expect=run
# summary: equality, order, hashing and lookup across types -- numbers of every kind, None in lists, tuples and keys,
#   functions, containers of other element types, dataclass order, and subclasses that answer for their base
# exercises: 03-semantics/operators-dunders.md, 02-runtime-library/collections.md

from __future__ import annotations
from collections import OrderedDict
from dataclasses import dataclass
from typing import Callable
from test_registry import ITestRegistry


@dataclass(order=True)
class _Row:
    a: int | None
    b: str | None


@dataclass(order=True)
class _Pair:
    a: int
    b: str


class _Level:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, other: _Level) -> bool:
        return self.n == other.n

    def __lt__(self, other: _Level) -> bool:
        return self.n < other.n

    def __le__(self, other: _Level) -> bool:
        return self.n <= other.n


class _Loud(_Level):
    """Asked first when it stands on the right."""

    def __lt__(self, other: _Level) -> bool:
        print("loud lt")
        return self.n < other.n

    def __le__(self, other: _Level) -> bool:
        print("loud le")
        return self.n <= other.n

    def __gt__(self, other: _Level) -> bool:
        print("loud gt")
        return self.n > other.n


class _Plain:
    pass


def _one() -> int:
    return 1


def _two() -> int:
    return 2


def _error(run: Callable[[], object | None]) -> str:
    try:
        return repr(run())
    except TypeError as e:
        return "TypeError: " + str(e)
    except ValueError as e:
        return "ValueError"
    except KeyError as e:
        return "KeyError: " + str(e)


def test_across_types() -> None:
    a: object = 1
    b: object = 2.5
    print(a < b, a <= b, a > b, a >= b)
    n: list[int | None] = [1, None]
    m: list[int | None] = [None, 1]
    print(n == m, n < n)
    s: list[str | None] = ["a", None]
    print(s == s, s == ["a", "b"])
    f: Callable[[], int] = _one
    g: Callable[[], int] = _two
    h: Callable[[], int] | None = None
    print(f == g, f == _one, hash(f) == hash(_one), h == f, {f: 1}[_one])
    t: tuple[int | None, str] = (None, "x")
    u: tuple[int | None, str] = (1, "x")
    ot: object = t
    ou: object = u
    print(ot == ou, ot == (None, "x"), ou in [ot], t == u, t in [t, u])
    d: dict[int | None, str] = {None: "n", 1: "o"}
    print(d[None], d.get(1), 1.0 in d, "x" in d, True in d)
    k: dict[float, int] = {1.0: 1, 1e300: 2}
    print(1 in k, True in k, 2 in k)
    z: dict[bool, int] = {True: 1}
    print(1 in z, 0 in z, 2 in z, 1.0 in z)
    y: dict[tuple[int, str], int] = {(1, "a"): 1}
    print((1.0, "a") in y, (1, 2) in y, (1,) in y, ("a", 1) in y)
    print({1: 2.0} == {1.0: 2}, {1: 2} == {1.0: 3.0}, {1: 2} == {2.0: 2.0}, {1: 1} == {1.0: 1.0, 2.0: 2.0})
    print({1, 2} == {1.0, 2.0}, {1, 2} <= {1.0, 3.0}, {1, 2} < {1.0, 2.0}, {1, 2} >= {1.0}, {1, 2, 3} <= {1.0})
    print([1, 2] == [1.0, 2.0], [1, 2] == [1.0], [1] == [1.0, 2.0], [1, 2] < [1.0, 3.0], (1, 2) < (1.0, 2.0, 3.0))
    print(_Row(1, "a") < _Row(2, None), _Pair(1, "a") <= _Pair(1, "a"), _Pair(1, "a") >= _Pair(1, "b"), _Pair(1, "a") > _Pair(0, "b"))
    o1: OrderedDict[str, int] = OrderedDict([("a", 1), ("b", 2)])
    o2: OrderedDict[str, int] = OrderedDict([("b", 2), ("a", 1)])
    print(o1 == o2, o1 == {"b": 2, "a": 1})


def _order(a: object, b: object) -> str:
    return _error(lambda: f"{a < b:d}{a <= b:d}{a > b:d}{a >= b:d}")


def test_order_of_objects() -> None:
    values: list[object] = [1, 2.5, True, False, "a", "b", 0x7FFFFFFFFFFFFFFF, 9223372036854775808.0, -1, 2 ** 53 + 1, 9007199254740992.0]
    for a in values:
        print(repr(a), [_order(a, b) for b in values], [a == b for b in values])
    print(_order(_Plain(), 1)[:60])


def test_order_with_none() -> None:
    rows: list[_Row] = [_Row(1, "a"), _Row(1, None), _Row(None, "a"), _Row(None, None), _Row(2, "b")]
    for a in rows:
        for b in rows:
            print(a == b, _rows(a, b))
    some: list[int | None] = [3, None, 1]
    print(_error(lambda: _sorted(some))[:40], [1, 2] < [1, 2, 3], [1, 2, 3] < [1, 2], (1, "a") < (1, "b"), (1, "b") < (1, "a"))
    pairs: list[_Pair] = [_Pair(1, "b"), _Pair(1, "a"), _Pair(0, "z")]
    print(sorted(pairs), _Pair(1, "a") <= _Pair(1, "b"), _Pair(1, "b") >= _Pair(1, "a"), _Pair(2, "a") > _Pair(1, "z"))


def _rows(a: _Row, b: _Row) -> str:
    return " ".join([_error(lambda: a < b)[:9], _error(lambda: a <= b)[:9], _error(lambda: a > b)[:9], _error(lambda: a >= b)[:9]])


def _sorted(items: list[int | None]) -> list[int | None]:
    items.sort()
    return items


def test_right_operand_first() -> None:
    low: _Level = _Level(1)
    high: _Level = _Loud(2)
    print(low < high, low <= high, low > high, high > low, high < low, low == high)


def test_nested_objects() -> None:
    a: object = (1, None, "x", (2, None))
    same: object = (1, None, "x", (2, None))
    others: list[object] = [(1, 2, "x", (2, None)), (1, None, "x"), (1, None, "x", (2, 3)), "x", 1, (1.0, None, "x", (2.0, None))]
    print(a == same, hash(a) == hash(same), [a == o for o in others], [o == a for o in others], a in others)
    lists: list[object] = [[1, 2], [1], {1: 2}, {1, 2}, frozenset([1, 2]), b"x", bytearray(b"x"), None or 0, 2.0, True, "x"]
    for x in lists:
        print([x == y for y in lists])


def test_lookups() -> None:
    one: Callable[[], int] = _one
    two: Callable[[], int] = _two
    d: dict[object, int] = {1: 1, "a": 2, (1, 2): 3, 2.5: 4, one: 5}
    print(d[1.0], d[True], d["a"], d[(1.0, 2)], d[2.5], d[one], two in d, (1, 3) in d, "b" in d, None in d)
    f: dict[float, str] = {0.5: "half", 2.0: "two"}
    print(f.get(2), 0.5 in f, 1 in f, "x" in f, None in f)
    b: dict[bool, str] = {True: "t", False: "f"}
    print(1 in b, 0.0 in b, 2 in b, "t" in b)
    n: dict[int | None, int] = {None: 1, 5: 2}
    big: dict[int, int] = {5: 1, 0x7FFFFFFFFFFFFFFF: 2}
    print(None in n, 5.0 in n, 5.5 in n, 6 in n, 1e300 in big, float("nan") in big, float("inf") in big, 9223372036854775808.0 in big)
    t: dict[tuple[int, str], int] = {(1, "a"): 1}
    print((1, "a") in t, (1.5, "a") in t, (1, 2) in t, (1, "a", 2) in t, 1 in t, None in t)
    v: dict[tuple[int, ...], int] = {(1, 2): 1, (): 0}
    print((1, 2) in v, (1.0, 2.0) in v, (1, "x") in v, () in v, (1,) in v)
    items: list[float] = [1.0, 2.5, float("nan")]
    print(items.count(1), items.index(2.5), 1 in items, True in items, "x" in items, None in items)
    names: list[str | None] = ["a", None, "b", None]
    print(names.count(None), names.index(None), names.index("b"), None in names, "c" in names)


def test_other_containers() -> None:
    a: OrderedDict[str, int] = OrderedDict([("a", 1), ("b", 2)])
    same: OrderedDict[str, float] = OrderedDict([("a", 1.0), ("b", 2.0)])
    less: OrderedDict[str, float] = OrderedDict([("a", 1.0)])
    turned: OrderedDict[str, float] = OrderedDict([("b", 2.0), ("a", 1.0)])
    print(a == same, a == less, a == turned, a == {"b": 2.0, "a": 1.0}, a == {"b": 2.0, "a": 1.5}, a == {"c": 2.0, "a": 1.0})
    print({1: "a"} == {1.0: "a"}, {1: "a"} == {1.5: "a"}, {1: "a"} == {1.0: "b"}, {1: "a"} == {1.0: "a", 2.0: "b"})
    for x in ({1, 2}, {1}, {3}, {1, 2, 3}):
        for y in ({1.0, 2.0}, {1.0}, {2.5}):
            print(x == y, x <= y, x < y, x >= y, x > y)
    print([1, 2] == [1.0, 2.0, 3.0], [1, 2, 3] == [1.0, 2.0], [] == [1.0][1:], [1, 2] == [1.0, 2.5])


def test_functions() -> None:
    f: Callable[[], int] = _one
    empty: Callable[[], int] | None = None
    anonymous: Callable[[], int] = lambda: 3
    print(f == _one, f == _two, _one == f, empty == f, hash(f) == hash(_one), f is not None, bool(f), {f: 1}[_one], f in [_two, _one])
    held: object = f
    g: Callable[[], int] = _two
    other: object = g
    print(held == f, held == other, hash(held) == hash(_one), anonymous() + f())


def _twice(n: int) -> int:
    return n * 2


def _thrice(n: int) -> int:
    return n * 3


def _truth[T](x: T) -> bool:
    return bool(x)


def test_functions_in_containers() -> None:
    fns: list[Callable[[int], int]] = [_twice, _thrice, _twice]
    print(_twice in fns, fns.index(_thrice), fns.count(_twice), fns[0] == _twice, _twice == fns[1], fns[0] != fns[2])
    fns.remove(_twice)
    g: Callable[[int], int] = _twice
    h: Callable[[int], int] | None = None
    print(len(fns), _truth(g), _truth(h), _truth(1), _truth(""), h == g, g == h, bool(h))


class _Key:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Key) and other.n == self.n


class _SubKey(_Key):
    pass


def _compare(x: _Key, y: _Key | None, z: object | None, s: str, b: _SubKey | None, bb: _SubKey) -> None:
    print(x == y, x != y, y == x, y != x, z == s, z != s, s == z, s != z, y == b, x == b, b == x, x != b, b != x, y != b, bb == y, y == bb, y != bb, bb != y)


def test_nullable_operands() -> None:
    _compare(_Key(1), _Key(1), "s", "s", _SubKey(1), _SubKey(1))
    _compare(_Key(1), None, None, "s", None, _SubKey(2))
    _compare(_Key(1), _Key(2), 1, "s", _SubKey(3), _SubKey(2))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_across_types, test_across_types.__name__)
    registry.add_test_method(test_order_of_objects, test_order_of_objects.__name__)
    registry.add_test_method(test_order_with_none, test_order_with_none.__name__)
    registry.add_test_method(test_right_operand_first, test_right_operand_first.__name__)
    registry.add_test_method(test_nested_objects, test_nested_objects.__name__)
    registry.add_test_method(test_lookups, test_lookups.__name__)
    registry.add_test_method(test_other_containers, test_other_containers.__name__)
    registry.add_test_method(test_functions, test_functions.__name__)
    registry.add_test_method(test_functions_in_containers, test_functions_in_containers.__name__)
    registry.add_test_method(test_nullable_operands, test_nullable_operands.__name__)
