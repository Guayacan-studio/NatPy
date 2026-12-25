# natpy-test: kind=error expect=error
# summary: every part of a decorator's two accepted shapes is checked
# expect-error: decorator wrapper 'wrapper' must declare exactly '*args: P.args' and '**kwargs: P.kwargs' and nothing else
# expect-error: decorator wrapper 'wrapper' must declare return type 'R', the decorator's TypeVar (function-decorators.md §3)
# expect-error: decorator 'no_signature' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'other_return' must declare return type 'Callable[P, R]'
# expect-error: decorator 'no_param_spec' must declare its ParamSpec type parameter 'P' as 'def no_param_spec[**P, ...](...)' (PEP 695) (function-decorators.md §4)
# expect-error: decorator 'no_type_var' must declare its TypeVar type parameter 'R' as 'def no_type_var[..., R](...)' (PEP 695) (function-decorators.md §4)
# expect-error: decorator 'returns_func' must end with 'return wrapper'
# expect-error: decorator factory 'nullable_func' parameter 'func' must default to None ('func: Callable[P, R] | None = None') (function-decorators.md §3)
# expect-error: decorator factory 'factory_other_return' must declare return type 'Callable[P, R]'
# expect-error: decorator 'factory_required' can take custom arguments only as a factory, whose first parameter is 'func: Callable[P, R] | None = None' (function-decorators.md §3)
# expect-error: decorator factory 'factory_no_guard' body must contain only the nested 'def decorate', the 'if func is not None: return decorate(func)' guard, and 'return decorate'
# expect-error: decorator factory 'factory_other_guard' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'factory_returns_func' must end with 'return decorate'
# expect-error: decorator factory 'factory_inner_returns_func' inner decorator must end with 'return wrapper'
# expect-error: decorator factory 'factory_inner_extra' inner decorator body must contain only the nested 'def wrapper' and 'return wrapper'
from __future__ import annotations

from functools import wraps
from typing import Callable


def extra_parameter[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(x: int, *args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


def no_kwargs[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args) -> R:
        return func(*args)

    return wrapper


def swapped[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.kwargs, **kwargs: P.args) -> R:
        return func(*args, **kwargs)

    return wrapper


def other_result[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> int:
        return 1

    return wrapper


def no_signature[**P, R](func: Callable[int]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


def other_return[**P, R](func: Callable[P, R]) -> int:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


def no_param_spec[R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


def no_type_var[**P](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


def returns_func[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return func


def nullable_func[**P, R](func: Callable[P, R] | None) -> Callable[P, R]:
    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return wrapper


def factory_other_return[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> int:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


def factory_required[**P, R](func: Callable[P, R], *, n: int = 1) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


def factory_no_guard[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        return wrapper

    return decorate


def factory_other_guard[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        return wrapper

    if n is not None:
        return decorate(func)
    return decorate


def factory_returns_func[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        return wrapper

    if func is not None:
        return decorate(func)
    return func


def factory_inner_returns_func[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        return func

    if func is not None:
        return decorate(func)
    return decorate


def factory_inner_extra[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(func: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return func(*args, **kwargs)

        print(1)

        return wrapper

    if func is not None:
        return decorate(func)
    return decorate


@extra_parameter
def use_extra_parameter(x: int) -> int:
    return x


@no_kwargs
def use_no_kwargs(x: int) -> int:
    return x


@swapped
def use_swapped(x: int) -> int:
    return x


@other_result
def use_other_result(x: int) -> int:
    return x


@no_signature
def use_no_signature(x: int) -> int:
    return x


@other_return
def use_other_return(x: int) -> int:
    return x


@no_param_spec
def use_no_param_spec(x: int) -> int:
    return x


@no_type_var
def use_no_type_var(x: int) -> int:
    return x


@returns_func
def use_returns_func(x: int) -> int:
    return x


@nullable_func
def use_nullable_func(x: int) -> int:
    return x


@factory_other_return
def use_factory_other_return(x: int) -> int:
    return x


@factory_required
def use_factory_required(x: int) -> int:
    return x


@factory_no_guard
def use_factory_no_guard(x: int) -> int:
    return x


@factory_other_guard
def use_factory_other_guard(x: int) -> int:
    return x


@factory_returns_func
def use_factory_returns_func(x: int) -> int:
    return x


@factory_inner_returns_func
def use_factory_inner_returns_func(x: int) -> int:
    return x


@factory_inner_extra
def use_factory_inner_extra(x: int) -> int:
    return x


def __main__() -> int:
    return 0
