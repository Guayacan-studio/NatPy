from __future__ import annotations

from collections.abc import Callable


def pick[T](a: T, f: Callable[[T], T] = lambda x: x, n: int = 1, *rest: int) -> T:
    return f(a)
