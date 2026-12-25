# Names a module binds to something else than the builtin or stdlib function of that name: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from array import array
from typing import Callable


class array:
    def __init__(self, x: int) -> None:
        pass


def set() -> list[int]:
    return []


ord: Callable[[str], int] = lambda q: 1


def rebound() -> None:
    a: array = array(1)
    b: Callable[[], list[int]] = set
    c: Callable[[str], int] = ord


def glue_without_its_import() -> None:
    a = __emit_cpp__[int]("1")  # ERR '__emit_cpp__' is used without 'from natpy import __emit_cpp__' -- the cpp-glue primitives must be imported like any other non-builtin symbol before use (docs/04-compiler-internals/cpp-glue.md)


def __main__() -> int:
    return 0
