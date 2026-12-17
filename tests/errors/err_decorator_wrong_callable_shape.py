# natpy-test: kind=error expect=error
# summary: a decorator definition whose `Callable[...]` annotation does not
#   follow the `Callable[P, R]` (ParamSpec, TypeVar) contract is rejected
# expect-error: must be annotated 'Callable[P, R]'
from __future__ import annotations
from functools import wraps
from typing import Callable


def mi_decorador[**P, R](func: Callable[[int, int], int]) -> Callable[[int, int], int]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)
    return wrapper


@mi_decorador
def f(x: int) -> int:
    return x