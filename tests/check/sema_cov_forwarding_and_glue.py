# The forwarding call of a decorator and `__emit_cpp__`: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

import functools
from typing import Callable

from natpy import __emit_cpp__


def fn(a: int, b: str = "x") -> int:
    return a


def forwards[**P, R](func: Callable[P, R]) -> Callable[P, R]:

    @functools.wraps(func)
    def w(*args: P.args, **kwargs: P.kwargs) -> R:
        missing(1)  # ERR name 'missing' is not defined
        fn(1)
        return func(*args, **kwargs)
    return w


def forwards_wrongly[**P, R](func: Callable[P, R]) -> Callable[P, R]:

    @functools.wraps(func)
    def w(*args: P.args, **kwargs: P.kwargs) -> R:
        func(1, **kwargs)  # ERR the decorator wrapper's callable parameter 'func' may only be called as 'func(*args, **kwargs)' to forward the wrapper's own arguments (function-decorators.md §6)
        func(*args)  # ERR the decorator wrapper's callable parameter 'func' may only be called as 'func(*args, **kwargs)' to forward the wrapper's own arguments (function-decorators.md §6)
        func(*args, k=kwargs)  # ERR the decorator wrapper's callable parameter 'func' may only be called as 'func(*args, **kwargs)' to forward the wrapper's own arguments (function-decorators.md §6)
        func(*[1], **kwargs)  # ERR the decorator wrapper's callable parameter 'func' may only be called as 'func(*args, **kwargs)' to forward the wrapper's own arguments (function-decorators.md §6)
        func(*args, **{})  # ERR the decorator wrapper's callable parameter 'func' may only be called as 'func(*args, **kwargs)' to forward the wrapper's own arguments (function-decorators.md §6)
        func(*args, *args)  # ERR the decorator wrapper's callable parameter 'func' may only be called as 'func(*args, **kwargs)' to forward the wrapper's own arguments (function-decorators.md §6)
        return func(*args, **kwargs)
    return w


@forwards
def decorated(a: int) -> int:
    return a


@forwards_wrongly
def decorated_wrongly(a: int) -> int:
    return a


def emit_cpp_arguments(x: str) -> None:
    __emit_cpp__[int]()  # ERR __emit_cpp__[T]() requires exactly one string-literal argument
    __emit_cpp__[int](1)  # ERR __emit_cpp__[T]() requires exactly one string-literal argument
    __emit_cpp__[int](x)  # ERR __emit_cpp__[T]() requires exactly one string-literal argument
    __emit_cpp__[int]("1", "2")  # ERR __emit_cpp__[T]() requires exactly one string-literal argument
    __emit_cpp__[missing]("1")  # ERR unresolved type name 'missing'
    a = __emit_cpp__[int]("1")


def __main__() -> int:
    return 0
