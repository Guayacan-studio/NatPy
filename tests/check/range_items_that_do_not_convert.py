# A `range` where items of another type than `int` are expected (builtins.md §3a): each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from typing import Iterable, Iterator, Sequence


def texts(xs: Iterable[str]) -> None: ...
def lists(xs: Iterable[list[int]]) -> None: ...
def objects(xs: list[object]) -> None: ...


def maybe(r: range | None, xs: list[str], flag: bool) -> None:
    a: Iterable[object] | None = r if flag else xs  # ERR a 'range | None' does not convert to '_Iterable[object] | None': narrow it with 'is not None' first


def maybe_both(r: range | None, ys: list[str] | None) -> None:
    print(r or ys)  # ERR a 'range | None' does not convert to '_Sized | None': narrow it with 'is not None' first


def __main__() -> int:
    texts(range(3))  # ERR cannot convert 'range' to '_Iterable[str]': its items are 'int'
    lists(range(3))  # ERR cannot convert 'range' to '_Iterable[list[int]]': its items are 'int'
    objects(range(3))  # ERR incompatible type: 'range' is not assignable to 'list[object]'
    a: Sequence[str] = range(2)  # ERR incompatible type: 'range' is not assignable to '_Sequence[str]'
    b: list[Iterable[str]] = [range(2)]  # ERR incompatible type: 'range' is not assignable to '_Iterable[str]'
    c: Iterator[object] = range(2)  # ERR cannot convert 'range' to '_Iterator[object]': it is no iterator, which iter() makes of it
    d: Iterator[int] = iter(range(2))
    return 0
