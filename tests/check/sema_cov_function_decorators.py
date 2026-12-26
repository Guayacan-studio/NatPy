# The options of `@lru_cache`, and decorators that name no decorator function: each line's exact diagnostics (function-decorators.md).
from __future__ import annotations

import math
from functools import cache, lru_cache, wraps
from typing import Callable, overload

if True:
    from math import cos as either
else:
    from math import sin as either

SIZE: int = 3


@cache()
def called(x: int) -> int:  # ERR maxsize must be an int literal >= 0 or None, and `typed` may only be False
    return x


@lru_cache(3, False, 3)
def three(x: int) -> int:  # ERR maxsize must be an int literal
    return x


@lru_cache(-1)
def negative(x: int) -> int:  # ERR maxsize must be an int literal
    return x


@lru_cache("a")
def text(x: int) -> int:  # ERR maxsize must be an int literal
    return x


@lru_cache(maxsize=SIZE)
def variable(x: int) -> int:  # ERR maxsize must be an int literal
    return x


@lru_cache(3, True)
def typed(x: int) -> int:  # ERR `typed` may only be False
    return x


@lru_cache(typed=True)
def typed_keyword(x: int) -> int:  # ERR `typed` may only be False
    return x


@lru_cache(size=1)
def unknown(x: int) -> int:  # ERR maxsize must be an int literal
    return x


@math.sqrt  # ERR decorator
def not_a_decorator(x: int) -> int:
    return x


@math.setter  # ERR decorator '@setter' is not a valid user-defined decorator definition
def no_property(x: int) -> int:
    return x


@either  # ERR decorator '@either' is not a valid user-defined decorator definition
def one_of_two(x: int) -> int:
    return x


class Aliased:
    @math.sqrt
    def f(self) -> int:  # ERR is decorated with a user-defined decorator, which is not yet implemented
        return 1

    g = f


@overload
def bodies(x: int) -> int:
    """A docstring is no body."""
@overload
def bodies(x: str) -> int:  # ERR only an overload whose parameters name a 'cython.*' type may have a body of its own
    print(x)
def bodies(x: int | str) -> int:
    return 4


def guarded[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        if SIZE > 5:
            return
        return func(*args, **kwargs)

    return wrapper


@guarded  # ERR the wrapper of decorator '@guarded' has a 'return' without a value, and 'sized' returns 'int'
def sized(x: int) -> int:
    return x


@guarded
def printed(x: int) -> None:
    print(x)
