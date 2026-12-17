# natpy-test: kind=error expect=error
# summary: a decorator definition using `@wraps` without importing it from
#   functools is rejected
# expect-error: 'from functools import wraps' is missing
from __future__ import annotations
from typing import Callable


def mi_decorador[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)
    return wrapper


@mi_decorador
def f(x: int) -> int:
    return x