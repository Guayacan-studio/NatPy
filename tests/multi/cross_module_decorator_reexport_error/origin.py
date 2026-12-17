from __future__ import annotations

from functools import wraps
from typing import Callable


def decorator[**P, R](func: Callable[[int], int]) -> Callable[[int], int]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper
