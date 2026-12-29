# natpy-test: kind=case expect=run
# summary: a `range` where an `Iterable` or a `Sequence` of a wider item type is expected: `object`, `float`, `int | None`
# exercises: 05-stdlib/builtins.md §3a, 03-semantics/generic-variance.md §4
from __future__ import annotations

from typing import Iterable, Iterator, Sequence, Sized, overload

from test_registry import ITestRegistry


def rwi_texts(xs: Iterable[object]) -> list[str]:
    return [str(x) for x in xs]


def rwi_third(xs: Sequence[object]) -> str:
    return f"{xs[2]} of {len(xs)}, {4 in xs}, {9 in xs}"


def rwi_halves(xs: Iterable[float]) -> list[float]:
    return [x / 2 for x in xs]


def rwi_present(xs: Iterable[int | None]) -> int:
    return len([x for x in xs if x is not None])


def rwi_maybe(xs: Iterable[object] | None = None) -> int:
    return -1 if xs is None else len(list(xs))


def rwi_first[T: Sequence[object]](xs: T) -> str:
    return str(xs[0])


@overload
def rwi_kind(x: str) -> str: ...
@overload
def rwi_kind(x: Iterable[object]) -> str: ...
def rwi_kind(x: str | Iterable[object]) -> str:
    if isinstance(x, str):
        return "text"
    return "items " + ",".join([str(i) for i in x])


class rwi_Holder:
    items: Iterable[object]

    def __init__(self, items: Iterable[object]) -> None:
        self.items = items


def rwi_give(n: int) -> Iterable[object]:
    return range(n)


def test_rwi_arguments() -> None:
    r = range(1, 4)
    assert rwi_texts(range(3)) == ["0", "1", "2"]
    assert rwi_texts(r) == ["1", "2", "3"] and rwi_texts(xs=r) == ["1", "2", "3"]
    assert rwi_third(range(0, 10, 2)) == "4 of 5, True, False"
    assert rwi_halves(range(3)) == [0.0, 0.5, 1.0]
    assert rwi_present(range(4)) == 4
    assert rwi_maybe(range(5)) == 5 and rwi_maybe() == -1
    assert rwi_first(range(7, 9)) == "7"
    assert rwi_kind(range(2)) == "items 0,1" and rwi_kind("a") == "text"


def test_rwi_slots() -> None:
    a: Iterable[object] = range(2)
    assert rwi_texts(a) == ["0", "1"]
    a = range(5, 6)
    assert rwi_texts(a) == ["5"]
    b: Sequence[object] | None = range(3)
    assert b is not None and b[1] == 1
    assert rwi_texts(rwi_Holder(range(2)).items) == ["0", "1"]
    assert rwi_texts(rwi_give(2)) == ["0", "1"]
    f = lambda n: rwi_texts(range(n))
    assert f(1) == ["0"]


def test_rwi_containers_and_branches() -> None:
    rows: list[Iterable[object]] = [range(2), ["a"], (1, "b")]
    assert [rwi_texts(row) for row in rows] == [["0", "1"], ["a"], ["1", "b"]]
    table: dict[str, Sequence[object]] = {"r": range(3)}
    table["s"] = range(1)
    assert [len(table["r"]), len(table["s"])] == [3, 1]
    pair: tuple[int, Iterable[object]] = (1, range(2))
    assert rwi_texts(pair[1]) == ["0", "1"]
    for flag in (True, False):
        c: Iterable[object] = range(2) if flag else ["x"]
        assert rwi_texts(c) == (["0", "1"] if flag else ["x"])
        words = ["y", "z"]
        d: Iterable[object] = words if flag else range(1)
        assert rwi_texts(d) == (["y", "z"] if flag else ["0"])
        e: Iterable[object] = range(0, 3 if flag else 0) or ["none"]
        assert rwi_texts(e) == (["0", "1", "2"] if flag else ["none"])


def rwi_chosen(r: range | None, words: list[str], flag: bool) -> list[int]:
    a: Iterable[object] = r or words
    b: Iterable[object] | None = range(3) if flag else None
    c: Iterable[int] | None = range(4) if flag else None
    d = range(2) if flag else words
    e = range(2) or [1, 2, 3]
    f: Iterable[object] = range(1) if flag else (range(2) if r is None else words)
    return [rwi_maybe(a), rwi_maybe(b), -1 if c is None else sum(c), len(d), e[1], rwi_maybe(f), len(r or words)]


def rwi_pair_or(p: tuple[int, int] | None, words: list[str]) -> list[str]:
    a: Iterable[object] = p or words
    return rwi_texts(a)


def test_rwi_joins() -> None:
    assert rwi_chosen(None, ["a"], True) == [1, 3, 6, 2, 1, 1, 1]
    assert rwi_chosen(range(4), ["a"], True) == [4, 3, 6, 2, 1, 1, 4]
    assert rwi_chosen(None, ["a"], False) == [1, -1, -1, 1, 1, 2, 1]
    assert rwi_chosen(range(4), ["a"], False) == [4, -1, -1, 1, 1, 1, 4]
    assert rwi_pair_or((1, 2), ["a"]) == ["1", "2"] and rwi_pair_or(None, ["a"]) == ["a"]
    rows = [range(2), [1, 2, 3]]
    assert [len(row) for row in rows] == [2, 3]


def rwi_union(x: range | Sequence[int]) -> str:
    return f"range to {x.stop}" if isinstance(x, range) else f"{len(x)} items"


def rwi_ranges() -> Iterator[range]:
    yield range(2)
    yield range(3)


def test_rwi_ranges_kept() -> None:
    assert rwi_union(range(4)) == "range to 4" and rwi_union([1, 2]) == "2 items"
    for flag in (True, False):
        a: Iterable[object] = range(1) if flag else range(3)
        assert len(rwi_texts(a)) == (1 if flag else 3)
        b: range = range(1, 5) if flag else range(6)
        assert b.stop == (5 if flag else 6)
        c: object = rwi_ranges() if flag else range(2)
        assert isinstance(c, range) != flag
    d = [range(2), None]
    assert d[0] is not None and d[1] is None
    assert [r.stop for r in rwi_ranges()] == [2, 3]


def rwi_none_is_held(n: None) -> bool:
    try:
        assert isinstance(n, rwi_Holder)
    except AssertionError:
        return False
    return True


def test_rwi_none() -> None:
    assert not rwi_none_is_held(None)


def test_rwi_sized() -> None:
    s: Sized = range(3)
    assert len(s) == 3
    several: list[Sized] = [range(2), "abc", [1]]
    assert [len(x) for x in several] == [2, 3, 1]


def test_rwi_view_is_the_range() -> None:
    a: Sequence[object] = range(1, 7, 2)
    assert str(a) == "range(1, 7, 2)" and list(reversed(a)) == [5, 3, 1]
    assert isinstance(a, range) and a.stop == 7
    b: Sequence[int] | None = range(4)
    assert isinstance(b, range) and b.stop == 4
    c: Sequence[int] = [1]
    assert not isinstance(c, range) and not isinstance(c, (range, str))


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_rwi_arguments, test_rwi_arguments.__name__)
    registry.add_test_method(test_rwi_slots, test_rwi_slots.__name__)
    registry.add_test_method(test_rwi_containers_and_branches, test_rwi_containers_and_branches.__name__)
    registry.add_test_method(test_rwi_joins, test_rwi_joins.__name__)
    registry.add_test_method(test_rwi_ranges_kept, test_rwi_ranges_kept.__name__)
    registry.add_test_method(test_rwi_none, test_rwi_none.__name__)
    registry.add_test_method(test_rwi_sized, test_rwi_sized.__name__)
    registry.add_test_method(test_rwi_view_is_the_range, test_rwi_view_is_the_range.__name__)
