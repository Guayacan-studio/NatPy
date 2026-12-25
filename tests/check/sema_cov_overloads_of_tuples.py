# Overloads selected by a tuple, an item or an object: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import cython
from typing import overload


class Grid:
    @overload
    def __getitem__(self, k: tuple[int, int]) -> int: ...
    @overload
    def __getitem__(self, k: str) -> int: ...
    def __getitem__(self, k: object) -> int:
        return 1


class Nat:
    @overload
    def __getitem__(self, k: cython.int) -> int: ...
    @overload
    def __getitem__(self, k: str) -> int: ...
    def __getitem__(self, k: object) -> int:
        return 1


@overload
def pair(a: tuple[int, str]) -> int: ...
@overload
def pair(a: str) -> int: ...
def pair(a: object) -> int:
    return 1


@overload
def int_or_object(a: int) -> int: ...
@overload
def int_or_object(a: object) -> int: ...
def int_or_object(a: object) -> int:
    return 1


def tuples_and_objects[T](g: Grid, n: Nat, t: tuple[int], x: T, c: bool, i: int, tt: tuple[int, int]) -> None:
    g[1, 2]
    g[tt]
    n[1]
    pair((*t, "a"))
    pair((1, "a"))
    int_or_object(x)
    int_or_object(i if c else 0.5)


def tuples_and_objects_rejected[T](g: Grid, n: Nat, t: tuple[int], x: T, c: bool, i: int, tt: tuple[int, int]) -> None:
    pair((missing, "a"))  # ERR name 'missing' is not defined


def __main__() -> int:
    return 0
