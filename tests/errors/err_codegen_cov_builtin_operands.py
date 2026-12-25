# natpy-test: kind=error expect=error error-stage=check
# summary: builtins on an operand that may be None, and an iterable of no pairs given to a generic that takes pairs
# expect-error: cannot take the absolute value of a possibly-None value of type 'int | None'
# expect-error: cannot round a possibly-None value of type 'int | None'
# expect-error: cannot order a possibly-None value of type 'str | None'
# expect-error: 'str' is not assignable to '_Iterable[tuple[K, V]] | None': its items are no tuples
# expect-error: 'list[str]' is not assignable to '_Iterable[tuple[A, B]]': its items are no tuples
from __future__ import annotations

from collections.abc import Iterable


def count[A, B](items: Iterable[tuple[A, B]]) -> int:
    return sum(1 for _ in items)


def f(n: int | None, s: str | None) -> None:
    print(abs(n))
    print(round(n, 1))
    print(max(s, s))
    print(len(dict("ab")))
    words = ["ab"]
    print(count(words))


def __main__() -> int:
    f(None, None)
    return 0
