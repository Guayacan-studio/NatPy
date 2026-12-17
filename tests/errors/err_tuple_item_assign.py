# natpy-test: kind=error expect=error error-stage=check
# summary: tuples are immutable -- item assignment on a `tuple[T, ...]` is a compile-time error
# expect-error: 'tuple' object does not support item assignment
from __future__ import annotations


def f(t: tuple[int, ...]) -> None:
    t[0] = 1
