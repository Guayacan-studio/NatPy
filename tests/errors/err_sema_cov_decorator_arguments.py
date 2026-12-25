# natpy-test: kind=error expect=error
# summary: a decorator's custom arguments are literals
# expect-error: decorator custom argument 'n' on '@given_positive' must be a compile-time constant
# expect-error: decorator custom argument 'n' on '@given_negative_text' must be a compile-time constant
# expect-error: decorator custom argument 'n' on '@given_negative_bool' must be a compile-time constant
# expect-error: decorator custom argument 'n' on '@given_bytes' must be a compile-time constant
# expect-error: decorator custom argument 'n' on '@given_negative_sum' must be a compile-time constant
# expect-error: decorator custom argument 'n' on '@given_name' must be a compile-time constant
from __future__ import annotations

from functools import wraps
from typing import Callable


def use_plain(x: int) -> int:
    return x


def given_positive[**P, R](func: Callable[P, R] | None = None, *, n: object = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_given_positive(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_given_positive

    if func is not None:
        return decorate(func)
    return decorate


@given_positive(n=+1)
def use_given_positive(x: int) -> int:
    return x


def given_negative_text[**P, R](func: Callable[P, R] | None = None, *, n: object = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_given_negative_text(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_given_negative_text

    if func is not None:
        return decorate(func)
    return decorate


@given_negative_text(n=-"s")
def use_given_negative_text(x: int) -> int:
    return x


def given_negative_bool[**P, R](func: Callable[P, R] | None = None, *, n: object = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_given_negative_bool(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_given_negative_bool

    if func is not None:
        return decorate(func)
    return decorate


@given_negative_bool(n=-True)
def use_given_negative_bool(x: int) -> int:
    return x


def given_bytes[**P, R](func: Callable[P, R] | None = None, *, n: object = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_given_bytes(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_given_bytes

    if func is not None:
        return decorate(func)
    return decorate


@given_bytes(n=b"s")
def use_given_bytes(x: int) -> int:
    return x


def given_negative_sum[**P, R](func: Callable[P, R] | None = None, *, n: object = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_given_negative_sum(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_given_negative_sum

    if func is not None:
        return decorate(func)
    return decorate


@given_negative_sum(n=-(1 + 1))
def use_given_negative_sum(x: int) -> int:
    return x


def given_name[**P, R](func: Callable[P, R] | None = None, *, n: object = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_given_name(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_given_name

    if func is not None:
        return decorate(func)
    return decorate


@given_name(n=use_plain)
def use_given_name(x: int) -> int:
    return x


def __main__() -> int:
    return 0
