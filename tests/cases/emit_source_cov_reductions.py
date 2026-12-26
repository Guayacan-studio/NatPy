# natpy-test: kind=case expect=run
# summary: sum, min, max, join, next, dict, set, list and tuple over generator expressions and list displays whose
#   items need a conversion or whose order runs user code; percent formats with a spread; conditional
#   expressions as statements; assertions of calls
# exercises: 03-semantics/control-flow.md, 02-runtime-library/collections.md
from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from enum import StrEnum
from natpy import value_type
from test_registry import ITestRegistry


class S(StrEnum):
    A = "a"
    B = "b"


class V:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __add__(self, o: V) -> V:
        return V(self.n + o.n)

    def __lt__(self, o: V) -> bool:
        return self.n < o.n


class B:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class D(B):
    pass


def joins(xs: list[int]) -> list[object]:
    return [b"-".join(bytes([x]) for x in xs), ",".join(s for s in S), ", ".join(str(x) for x in xs)]


def sums(xs: list[int]) -> list[object]:
    return [sum(x * 0.5 for x in xs), sum((x * 0.5 for x in xs), 1), sum(x > 1 for x in xs)]


def maxes(xs: list[int]) -> list[object]:
    m: float = max(x for x in xs)
    e: list[int] = []
    return [m > 1.5, max([V(x) for x in xs]).n, min((x for x in e), default=7), max((x for x in xs), key=lambda q: -q)]


def dict_of(ps: list[tuple[str, int]]) -> list[object]:
    a = dict(p for p in ps)
    b = dict([(k, v) for k, v in ps])
    c: dict[str, float] = dict((k, v) for k, v in ps)
    d = dict((k, *(1,)) for k, v in ps)
    return [a, b, c["a"] == 1, d]


def sets_of(xs: list[int]) -> list[object]:
    a = set([x for x in xs])
    b: set[float] = set(x for x in xs)
    c: set[B] = set(D(x) for x in xs)
    return [len(a), len(b), len(c)]


def lists_of(ds: Iterable[D], it: Iterator[D]) -> list[object]:
    a: list[B] = list(ds)
    b: list[B] = list(it)
    return [len(a), b[0].n]


def ds() -> Iterator[D]:
    yield D(4)


def tups(xs: list[int]) -> list[object]:
    a = tuple(xs)
    b = tuple(x + 1 for x in xs)
    c = tuple([x + 1 for x in xs])
    return [str(a), str(b), str(c)]


def fmt(t: tuple[int, int], c: bool, n: int) -> list[object]:
    m: int = (1 if c else n) * 3
    return [b"%d %d" % (*t,), "%d %d" % (*t,), m, (1 if c else n) + 2, f"{n:{t[0]}}", f"{t}{n!r:>4}", "%s" % (S.A,)]


def stmts(xs: list[int], c: bool, d: bool) -> None:
    xs.append(1) if c else (xs.append(2) if d else xs.clear())
    c and xs.append(5)
    assert xs.append(9) is None
    assert xs, "empty"
    assert not c, "c"


def nxt(xs: list[int]) -> list[object | None]:
    return [next(x for x in xs), next((x for x in xs if x > 9), None), next((x for x in xs if x > 9), len(xs))]


def test_reductions() -> None:
    assert str(joins([1, 2])) == "[b'\\x01-\\x02', 'a,b', '1, 2']"
    assert str(sums([1, 2])) == '[1.5, 2.5, 1]'
    assert str(maxes([1, 2])) == '[True, 2, 7, 1]'
    assert str(dict_of([("a", 1)])) == "[{'a': 1}, {'a': 1}, True, {'a': 1}]"
    assert str(sets_of([1, 2])) == '[2, 2, 2]'
    assert str(lists_of([D(1)], ds())) == '[1, 4]'
    assert str(tups([1, 2])) == "['(1, 2)', '(2, 3)', '(2, 3)']"
    assert str(fmt((3, 4), True, 5)) == "[b'3 4', '3 4', 3, 3, '  5', '(3, 4)   5', 'a']"
    assert str(fmt((3, 4), False, 5)) == "[b'3 4', '3 4', 15, 7, '  5', '(3, 4)   5', 'a']"
    assert str(nxt([3])) == '[3, None, 1]'
    ys: list[int] = [0]
    stmts(ys, False, True)
    stmts(ys, False, False)
    assert str(ys) == '[9]'


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_reductions, test_reductions.__name__)
