# natpy-test: kind=error expect=error
# summary: the functions whose union parameter cannot expand into overloads
# expect-error: union parameter of '__contains__' is not supported: only the binary operator dunders (and ordinary methods, functions, and the item-access/__init__ dunders) can be overloaded
# expect-error: union parameter of '__natpy_set_size': a property accessor cannot be overloaded
# expect-error: union parameter of 'decorated': a function with a user-defined decorator cannot be overloaded
# expect-error: union parameter of 'generic' cannot expand over a type parameter: 'generic' declares its own type parameters
# expect-error: union parameters of 'many' expand to 81 signatures (limit 64)
from __future__ import annotations

from functools import wraps
from typing import Callable


def traced[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


@traced
def decorated(x: int | str) -> int:
    return 1


def generic[T](x: T, y: int | str) -> int:
    return 1


def many(a: int | str | float, b: int | str | float, c: int | str | float, d: int | str | float) -> int:
    return 1


class Holder:
    def __contains__(self, x: int | str) -> bool:
        return True

    @property
    def size(self) -> int:
        return 1

    @size.setter
    def size(self, value: int | str) -> None:
        pass


def __main__() -> int:
    return 0
