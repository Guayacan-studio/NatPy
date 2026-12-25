from __future__ import annotations

from collections.abc import Callable
from functools import wraps

type Row = list[int]
type Pairs[T] = list[tuple[T, T]]


def logged[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper
