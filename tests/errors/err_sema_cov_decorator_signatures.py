# natpy-test: kind=error expect=error
# summary: a decorator definition takes one 'Callable[P, R]' and returns one
# expect-error: decorator 'positional_only' must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator 'no_parameter' must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator 'extra_args' must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator 'extra_kwargs' must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator 'custom_argument' can take custom arguments only as a factory, whose first parameter is 'func: Callable[P, R] | None = None'
# expect-error: decorator 'func_untyped' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'func_three' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'func_listed' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'func_of_list' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'func_of_literal' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'func_of_dict' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'func_minus' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'func_or_int' parameter 'func' must be annotated 'Callable[P, R]'
# expect-error: decorator 'result_untyped' must declare return type 'Callable[P, R]'
# expect-error: decorator 'result_swapped' must declare return type 'Callable[P, R]'
# expect-error: decorator 'spec_as_typevar' must declare its ParamSpec type parameter 'P'
# expect-error: decorator 'typevar_as_spec' must declare its TypeVar type parameter 'R'
# expect-error: decorator 'with_docstring' body must contain only the nested 'def wrapper' and 'return wrapper'
# expect-error: decorator 'no_wrapper' body must contain only the nested 'def wrapper' and 'return wrapper'
# expect-error: decorator 'no_return' body must contain only the nested 'def wrapper' and 'return wrapper'
# expect-error: decorator 'returns_nothing' must end with 'return w_returns_nothing'
# expect-error: decorator 'returns_call' must end with 'return w_returns_call'
from __future__ import annotations

from functools import wraps
from typing import Callable


def positional_only[**P, R](func: Callable[P, R], /) -> Callable[P, R]:
    @wraps(func)
    def w_positional_only(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_positional_only


@positional_only
def use_positional_only(x: int) -> int:
    return x


def no_parameter[**P, R]() -> Callable[P, R]:
    @wraps(func)
    def w_no_parameter(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_no_parameter


@no_parameter
def use_no_parameter(x: int) -> int:
    return x


def extra_args[**P, R](func: Callable[P, R], *more: int) -> Callable[P, R]:
    @wraps(func)
    def w_extra_args(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_extra_args


@extra_args
def use_extra_args(x: int) -> int:
    return x


def extra_kwargs[**P, R](func: Callable[P, R], **more: int) -> Callable[P, R]:
    @wraps(func)
    def w_extra_kwargs(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_extra_kwargs


@extra_kwargs
def use_extra_kwargs(x: int) -> int:
    return x


def custom_argument[**P, R](func: Callable[P, R], *, n: int = 1) -> Callable[P, R]:
    @wraps(func)
    def w_custom_argument(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_custom_argument


@custom_argument
def use_custom_argument(x: int) -> int:
    return x


def func_untyped[**P, R](func) -> Callable[P, R]:
    @wraps(func)
    def w_func_untyped(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_untyped


@func_untyped
def use_func_untyped(x: int) -> int:
    return x


def func_three[**P, R](func: Callable[P, R, R]) -> Callable[P, R]:
    @wraps(func)
    def w_func_three(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_three


@func_three
def use_func_three(x: int) -> int:
    return x


def func_listed[**P, R](func: Callable[[int], R]) -> Callable[P, R]:
    @wraps(func)
    def w_func_listed(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_listed


@func_listed
def use_func_listed(x: int) -> int:
    return x


def func_of_list[**P, R](func: Callable[P, list[R]]) -> Callable[P, R]:
    @wraps(func)
    def w_func_of_list(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_of_list


@func_of_list
def use_func_of_list(x: int) -> int:
    return x


def func_of_literal[**P, R](func: Callable[1, R]) -> Callable[P, R]:
    @wraps(func)
    def w_func_of_literal(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_of_literal


@func_of_literal
def use_func_of_literal(x: int) -> int:
    return x


def func_of_dict[**P, R](func: dict[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_func_of_dict(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_of_dict


@func_of_dict
def use_func_of_dict(x: int) -> int:
    return x


def func_minus[**P, R](func: Callable[P, R] - None) -> Callable[P, R]:
    @wraps(func)
    def w_func_minus(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_minus


@func_minus
def use_func_minus(x: int) -> int:
    return x


def func_or_int[**P, R](func: Callable[P, R] | int) -> Callable[P, R]:
    @wraps(func)
    def w_func_or_int(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_func_or_int


@func_or_int
def use_func_or_int(x: int) -> int:
    return x


def result_untyped[**P, R](func: Callable[P, R]):
    @wraps(func)
    def w_result_untyped(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_result_untyped


@result_untyped
def use_result_untyped(x: int) -> int:
    return x


def result_swapped[**P, R](func: Callable[P, R]) -> Callable[R, P]:
    @wraps(func)
    def w_result_swapped(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_result_swapped


@result_swapped
def use_result_swapped(x: int) -> int:
    return x


def spec_as_typevar[P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_spec_as_typevar(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_spec_as_typevar


@spec_as_typevar
def use_spec_as_typevar(x: int) -> int:
    return x


def typevar_as_spec[**P, **R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_typevar_as_spec(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_typevar_as_spec


@typevar_as_spec
def use_typevar_as_spec(x: int) -> int:
    return x


def with_docstring[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Doc."""
    @wraps(func)
    def w_with_docstring(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_with_docstring


@with_docstring
def use_with_docstring(x: int) -> int:
    return x


def no_wrapper[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    print(1)
    return w_no_wrapper


@no_wrapper
def use_no_wrapper(x: int) -> int:
    return x


def no_return[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_no_return(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    print(1)


@no_return
def use_no_return(x: int) -> int:
    return x


def returns_nothing[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_returns_nothing(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return


@returns_nothing
def use_returns_nothing(x: int) -> int:
    return x


def returns_call[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    @wraps(func)
    def w_returns_call(*args: P.args, **kwargs: P.kwargs) -> R:
        return func(*args, **kwargs)

    return w_returns_call()


@returns_call
def use_returns_call(x: int) -> int:
    return x


def __main__() -> int:
    return 0
