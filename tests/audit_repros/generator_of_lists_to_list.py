# list() over a generator that yields list[str] is rejected:
#   "cannot convert 'Generator[list[str]]' to '_Iterable[list[str]]': ... 'str' has no nominal path to 'list[str]'"
# CPython prints: [['a', 'b', 'c'], ['d', 'e', 'f'], ['g', 'h']]
from __future__ import annotations
from typing import Iterator


def chunks(xs: list[str], n: int) -> Iterator[list[str]]:
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def __main__() -> int:
    print(list(chunks(list("abcdefgh"), 3)))
    return 0
