# natpy-test: kind=error expect=error
# summary: a wrapper body that calls the callable parameter in a
#   non-forwarding shape (`func(x)`) is rejected in the wrapper body
# expect-error: may only be called as
from __future__ import annotations
from functools import wraps
from typing import Callable


def mi_decorador[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(args)
    return wrapper


@mi_decorador
def f(a: int) -> int:
    return a