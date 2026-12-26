# natpy-test: kind=error expect=error error-stage=check
# summary: `in` over a generator, whatever its items are: it has no `__contains__`
# expect-error: not 'Generator[int]': test its items with any()
# expect-error: not 'Generator[str]': test its items with any()
# expect-error: not 'Generator[list[int]]': test its items with any()
from __future__ import annotations

from collections.abc import Iterator


def numbers(n: int) -> Iterator[int]:
    yield n


def words(s: str) -> Iterator[str]:
    yield s


def lists(n: int) -> Iterator[list[int]]:
    yield [n]


def __main__() -> int:
    print(1 in numbers(1), "a" not in words("a"), [1] in lists(1))
    return 0
