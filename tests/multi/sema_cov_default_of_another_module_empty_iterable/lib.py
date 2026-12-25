from __future__ import annotations

from collections.abc import Iterable


def count[T](a: T, more: Iterable[T] | None = (), n: int = 1, *rest: int) -> int:
    return n if more is None else n + len(list(more))
