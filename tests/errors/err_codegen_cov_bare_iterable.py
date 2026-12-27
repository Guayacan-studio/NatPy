# natpy-test: kind=error expect=error error-stage=check
# summary: a variable annotated with an `Iterable` or `Iterator` that names no item type
# expect-error: generic class '_Iterable' needs its type arguments here: '_Iterable[T]'
# expect-error: generic class '_Iterator' needs its type arguments here: '_Iterator[T]'
from __future__ import annotations

from collections.abc import Iterable, Iterator


def ints() -> Iterator[int]:
    yield 1


def __main__() -> int:
    a: Iterable = ints()
    b: Iterator | None = ints()
    print(a is None, b is None)
    return 0
