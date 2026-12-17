# natpy-test: kind=error expect=error
# summary: a decorator custom argument that is a variable (not a compile-time
#   constant) is rejected at application time
# expect-error: must be a compile-time constant
from __future__ import annotations
from functools import wraps
from typing import Callable


def trazar[**P, R](func: Callable[P, R] | None = None, *, prefijo: str = "DEBUG") -> Callable[P, R]:
    def decorador(actual_func: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual_func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual_func(*args, **kwargs)
        return wrapper
    if func is not None:
        return decorador(func)
    return decorador


variable: str = "x"


@trazar(prefijo=variable)
def f(a: int) -> int:
    return a