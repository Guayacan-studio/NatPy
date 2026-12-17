from __future__ import annotations

from functools import wraps
from typing import Callable


def inspect[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        print("A|" + func.__name__ + "|" + func.__qualname__ + "|" + func.__module__ + "|" + func.__doc__)
        return func(*args, **kwargs)
    return wrapper


def tagged[**P, R](func: Callable[P, R] | None = None, *, label: str = "DEFAULT", repeat: int = 1) -> Callable[P, R]:
    def decorate(actual_func: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual_func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            count: int = 0
            while count < repeat:
                print("B|" + label + "|" + actual_func.__name__)
                count = count + 1
            return actual_func(*args, **kwargs)
        return wrapper

    if func is not None:
        return decorate(func)
    return decorate
