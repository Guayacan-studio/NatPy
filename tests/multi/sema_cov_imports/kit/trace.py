from __future__ import annotations

from collections.abc import Callable
from functools import wraps


def traced[**P, R](func: Callable[P, R] | None = None, *, text: str) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            print("traced " + text)
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate
