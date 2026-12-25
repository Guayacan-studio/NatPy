# Values that a `Callable` slot gives no type: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import array as am
from array import array
from typing import Callable, Protocol


class PG[T](Protocol):
    def m(self) -> T: ...


def take_callable_int_int_int(a: Callable[[int, int], int]) -> int:
    return 1


def case_take_callable_int_int_int_pg() -> None:
    take_callable_int_int_int(PG)  # ERR 'PG' is a generic class: as a value it needs its type arguments, e.g. 'PG[int]'


def case_max_words_key_am_array(words: list[str]) -> None:
    y = max(words, key=am.array)  # ERR the type of this expression is not known: it applies an operation its operands do not have


def __main__() -> int:
    return 0
