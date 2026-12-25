# natpy-test: kind=error expect=error
# summary: a decorator's wrapper is '@wraps(func)' over exactly '*args: P.args, **kwargs: P.kwargs'
# expect-error: decorator wrapper 'w_args_untyped' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'w_kwargs_untyped' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'w_kwargs_of_ints' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'w_args_of_another' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'w_args_missing' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'w_wrapper_keyword_only' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'w_wrapper_positional_only' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'w_wrapper_result_untyped' must declare return type 'R', the decorator's TypeVar
# expect-error: decorator wrapper 'w_wraps_bare' is missing the mandatory '@wraps(func)' decorator
# expect-error: decorator wrapper 'w_wraps_two' is missing the mandatory '@wraps(func)' decorator
# expect-error: decorator wrapper 'w_wraps_none' is missing the mandatory '@wraps(func)' decorator
# expect-error: decorator wrapper 'w_wraps_literal' is missing the mandatory '@wraps(func)' decorator
# expect-error: decorator wrapper 'w_wraps_keyword' is missing the mandatory '@wraps(func)' decorator
from __future__ import annotations

from functools import wraps
from typing import Callable


def args_untyped[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_args_untyped(*args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_args_untyped


@args_untyped
def use_args_untyped(x: int) -> int:
    return x


def kwargs_untyped[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_kwargs_untyped(*args: P.args, **kwargs) -> R:
        return func(*args, **kwargs)

    return w_kwargs_untyped


@kwargs_untyped
def use_kwargs_untyped(x: int) -> int:
    return x


def kwargs_of_ints[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_kwargs_of_ints(*args: P.args, **kwargs: int) -> R:
        return func(*args, **kwargs)

    return w_kwargs_of_ints


@kwargs_of_ints
def use_kwargs_of_ints(x: int) -> int:
    return x


def args_of_another[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_args_of_another(*args: R.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_args_of_another


@args_of_another
def use_args_of_another(x: int) -> int:
    return x


def args_missing[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_args_missing(**kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_args_missing


@args_missing
def use_args_missing(x: int) -> int:
    return x


def wrapper_keyword_only[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_wrapper_keyword_only(*args: P.args, k: int, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_wrapper_keyword_only


@wrapper_keyword_only
def use_wrapper_keyword_only(x: int) -> int:
    return x


def wrapper_positional_only[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_wrapper_positional_only(x: int, /, *args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_wrapper_positional_only


@wrapper_positional_only
def use_wrapper_positional_only(x: int) -> int:
    return x


def wrapper_result_untyped[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_wrapper_result_untyped(*args: P.args, **kwargs: P.kwargs):
        return func(*args, **kwargs)

    return w_wrapper_result_untyped


@wrapper_result_untyped
def use_wrapper_result_untyped(x: int) -> int:
    return x


def wraps_bare[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps
    def w_wraps_bare(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_wraps_bare


@wraps_bare
def use_wraps_bare(x: int) -> int:
    return x


def wraps_two[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func, 1)
    def w_wraps_two(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_wraps_two


@wraps_two
def use_wraps_two(x: int) -> int:
    return x


def wraps_none[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps()
    def w_wraps_none(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_wraps_none


@wraps_none
def use_wraps_none(x: int) -> int:
    return x


def wraps_literal[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(1)
    def w_wraps_literal(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_wraps_literal


@wraps_literal
def use_wraps_literal(x: int) -> int:
    return x


def wraps_keyword[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func, updated=())
    def w_wraps_keyword(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_wraps_keyword


@wraps_keyword
def use_wraps_keyword(x: int) -> int:
    return x


def __main__() -> int:
    return 0
