# natpy-test: kind=error expect=error error-stage=check
# summary: a generator stored into an `Iterable` or `Iterator` that names no item type
# expect-error: '_Iterable' does not say what it yields: write 'Iterable[int]'
# expect-error: '_Iterator' does not say what it yields: write 'Iterable[int]'
from __future__ import annotations

from collections.abc import Iterable, Iterator


def ints() -> Iterator[int]:
    yield 1


def __main__() -> int:
    a: Iterable = ints()
    b: Iterator | None = ints()
    print(a is None, b is None)
    return 0
