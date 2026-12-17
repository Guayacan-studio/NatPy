from __future__ import annotations

from functools import wraps
from typing import Callable


def decorator[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        print("decorator-enter")
        return func(*args, **kwargs)

    return wrapper
