# Empty displays whose elements nothing says: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from typing import Iterator


def gen(n: int) -> Iterator[int]:
    yield n


def subscripted(b: bool) -> None:
    ({} if b else {}).get(1)  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type
    ([] if b else [])[0]  # ERR 'list' object is not subscriptable


def beside_a_generator(b: bool) -> None:
    y = ((), gen(1)) if b else ([], gen(2))  # ERR cannot infer the type of this expression: nothing says what its elements are -- annotate the variable it goes into, or give its empty display a type


def __main__() -> int:
    return 0
