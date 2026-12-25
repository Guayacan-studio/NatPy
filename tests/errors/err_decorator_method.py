# natpy-test: kind=error expect=error
# summary: decorating an instance method or a generic function with a user-defined decorator is
#   rejected (v1 supports non-generic free functions only)
# expect-error: decorate free functions only
# expect-error: generic function 'identity' cannot take a user-defined decorator
from __future__ import annotations
from functools import wraps
from typing import Callable


def mi_decorador[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)
    return wrapper


class C:
    @mi_decorador
    def m(self, a: int) -> int:
        return a


@mi_decorador
def identity[T](x: T) -> T:
    return x
