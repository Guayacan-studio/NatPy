# natpy-test: kind=error expect=error
# summary: a decorator definition whose top-level body has an extra statement
#   (besides the nested def and the final return) is rejected
# expect-error: body must contain only the nested 'def wrapper'
from __future__ import annotations
from functools import wraps
from typing import Callable


def mi_decorador[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)
    print("extra")
    return wrapper


@mi_decorador
def f(x: int) -> int:
    return x