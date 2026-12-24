# natpy-test: kind=error expect=error error-stage=check
# summary: a function's type argument its arguments fixed is not widened to the slot's, since the list may be shared
# expect-error: cannot convert 'list[str]' to 'list[object]'
from __future__ import annotations


def same[T](xs: list[T]) -> list[T]:
    return xs


def names() -> list[str]:
    return ["b", "a"]


def __main__() -> int:
    xs: list[object] = same(names())
    return len(xs)
