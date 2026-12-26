from __future__ import annotations

from functools import wraps
from typing import Callable


def inspect[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        print("C|" + func.__name__ + "|" + func.__qualname__ + "|" + func.__module__)
        return func(*args, **kwargs)
    return wrapper


# Only for functions that return nothing, as its `return` does.
def quiet[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        if len(func.__name__) > 5:
            return
        return func(*args, **kwargs)
    return wrapper
