# natpy-test: kind=error expect=error error-stage=check
# summary: the value of `yield from` (the delegated generator's return value) is not supported
# expect-error: the value of 'yield from'
from __future__ import annotations
from typing import Iterator


def leaf() -> Iterator[int]:
    yield 1


def outer() -> Iterator[int]:
    x = yield from leaf()
    yield 2


def __main__() -> int:
    return 0
