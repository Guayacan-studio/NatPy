# natpy-test: kind=error expect=error
# summary: the custom arguments of a decorator factory
# expect-error: decorator '@tagged' custom arguments must be passed by keyword
# expect-error: decorator '@tagged' does not take a custom argument 'm'
# expect-error: decorator '@tagged' is missing required custom argument 'n'
from __future__ import annotations

from functools import wraps
from typing import Callable


def tagged[**P, R](func: Callable[P, R] | None = None, *, n: int) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


@tagged(3)
def positional(x: int) -> int:
    return x


@tagged(n=1, m=3)
def unknown(x: int) -> int:
    return x


@tagged()
def missing(x: int) -> int:
    return x


def __main__() -> int:
    return 0
