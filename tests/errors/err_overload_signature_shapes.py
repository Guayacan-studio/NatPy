# natpy-test: kind=error expect=error
# summary: what an @overload set and its one implementation must agree on
# expect-error: @overload of 'static' is not supported: every overload must agree with the implementation on @staticmethod/@classmethod
# expect-error: @overload of 'decorated' is not supported: a function with a user-defined decorator cannot be overloaded
# expect-error: @overload of 'generic' is not supported: a generic function (with its own type parameters) cannot be overloaded
# expect-error: @overload of 'arity' is not supported: each overload must declare the implementation's parameters
# expect-error: @overload of 'optional' is not supported: parameter 'x' is optional here but has no default in the implementation
# expect-error: @overload of 'keyword' is not supported: keyword-only parameter 'y' in an overloaded signature
# expect-error: @overload of 'repeated' repeats an earlier overload's parameter types
from __future__ import annotations

from functools import wraps
from typing import Callable, overload


def traced[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


@overload
def decorated(x: int) -> int: ...
@overload
def decorated(x: str) -> int: ...
@traced
def decorated(x: int | str) -> int:
    return 1


@overload
def generic[T](x: T, y: int) -> int: ...
@overload
def generic[T](x: T, y: str) -> int: ...
def generic[T](x: T, y: int | str) -> int:
    return 1


class Holder:
    @overload
    def static(self, x: int) -> int: ...
    @overload
    def static(self, x: str) -> int: ...
    @staticmethod
    def static(x: int | str) -> int:
        return 1


@overload
def arity(x: int) -> int: ...
@overload
def arity(x: str) -> int: ...
def arity(x: int | str, y: int = 1) -> int:
    return y


@overload
def optional(x: int = 1) -> int: ...
@overload
def optional(x: str) -> int: ...
def optional(x: int | str) -> int:
    return 1


@overload
def keyword(x: int, *, y: int) -> int: ...
@overload
def keyword(x: str, *, y: int) -> int: ...
def keyword(x: int | str, *, y: int) -> int:
    return y


@overload
def repeated(x: int) -> int: ...
@overload
def repeated(x: int) -> int: ...
def repeated(x: int) -> int:
    return x


def __main__() -> int:
    return 0
