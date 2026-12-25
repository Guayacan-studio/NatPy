# natpy-test: kind=error expect=error
# summary: a wrapper reads only the metadata its callable has at compile time
# expect-error: object has no attribute '__wrapped__'
from __future__ import annotations

from functools import wraps
from typing import Callable


def reads_wrapped[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        print(func.__name__, func.__wrapped__)
        return func(*args, **kwargs)

    return wrapper


@reads_wrapped
def f(x: int) -> int:
    return x


def __main__() -> int:
    return f(0)
