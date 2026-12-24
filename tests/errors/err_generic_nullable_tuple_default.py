# natpy-test: kind=error expect=error error-stage=check
# summary: a call that skips a `()` default of an `Iterable[T] | None` parameter to pass a later argument cannot spell
#   that default, and must not pass None for it
# expect-error: parameter 'xs' accepts None and the type of its default depends on a type parameter
# expect-error: parameter 'items' accepts None and the type of its default depends on a type parameter
from __future__ import annotations

from collections.abc import Iterable


def count[T](x: T, xs: Iterable[T] | None = (), n: int = 3) -> int:
    return (-1 if xs is None else len(list(xs))) + n


class Bag[T]:
    n: int

    def __init__(self, items: Iterable[T] | None = (), *, strict: bool = False) -> None:
        self.n = -1 if items is None else len(list(items)) + strict


def __main__() -> int:
    return count(1) + count(1, n=4) + Bag[int](strict=True).n
