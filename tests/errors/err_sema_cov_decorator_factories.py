# natpy-test: kind=error expect=error
# summary: a decorator factory is its nested decorator, the 'is not None' guard and the return
# expect-error: decorator factory 'guard_is' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_truth' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_number' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_chain' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_bare_return' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_returns_name' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_calls_other' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_no_argument' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_literal' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_keyword' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_no_return' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_two_statements' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_else' must contain exactly the 'if func is not None: return decorate(func)' guard and 'return decorate'
# expect-error: decorator factory 'guard_is_while' body must contain only the nested 'def decorate', the 'if func is not None: return decorate(func)' guard, and 'return decorate'
# expect-error: decorator factory 'factory_no_return' body must contain only the nested 'def decorate', the 'if func is not None: return decorate(func)' guard, and 'return decorate'
# expect-error: decorator factory 'factory_no_def' body must contain only the nested 'def decorate', the 'if func is not None: return decorate(func)' guard, and 'return decorate'
# expect-error: decorator factory 'factory_returns_nothing' must end with 'return decorate'
# expect-error: decorator factory 'default_not_none' parameter 'func' must default to None
# expect-error: decorator factory 'factory_result_untyped' must declare return type 'Callable[P, R]'
# expect-error: decorator factory 'inner_none' inner decorator must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator factory 'inner_two' inner decorator must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator factory 'inner_positional_only' inner decorator must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator factory 'inner_args' inner decorator must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator factory 'inner_keyword_only' inner decorator must take exactly one 'Callable[P, R]' parameter as its first parameter
# expect-error: decorator factory 'inner_untyped' inner decorator parameter 'actual' must be annotated 'Callable[P, R]'
# expect-error: decorator factory 'inner_swapped' inner decorator parameter 'actual' must be annotated 'Callable[P, R]'
# expect-error: decorator factory 'inner_result' inner decorator must declare return type 'Callable[P, R]'
# expect-error: decorator wrapper 'w_inner_wraps_outer' is missing the mandatory '@wraps(actual)' decorator
# expect-error: decorator factory 'inner_no_return' inner decorator body must contain only the nested 'def wrapper' and 'return wrapper'
# expect-error: decorator factory 'inner_no_wrapper' inner decorator body must contain only the nested 'def wrapper' and 'return wrapper'
# expect-error: decorator factory 'inner_returns_nothing' inner decorator must end with 'return w_inner_returns_nothing'
from __future__ import annotations

from functools import wraps
from typing import Callable


def use_plain(x: int) -> int:
    return x


def guard_is[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_is(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_is

    if func is None:
        return decorate(func)
    return decorate


@guard_is
def use_guard_is(x: int) -> int:
    return x


def guard_truth[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_truth(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_truth

    if func:
        return decorate(func)
    return decorate


@guard_truth
def use_guard_truth(x: int) -> int:
    return x


def guard_number[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_number(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_number

    if func is not 1:
        return decorate(func)
    return decorate


@guard_number
def use_guard_number(x: int) -> int:
    return x


def guard_chain[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_chain(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_chain

    if func is not None is not None:
        return decorate(func)
    return decorate


@guard_chain
def use_guard_chain(x: int) -> int:
    return x


def guard_bare_return[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_bare_return(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_bare_return

    if func is not None:
        return
    return decorate


@guard_bare_return
def use_guard_bare_return(x: int) -> int:
    return x


def guard_returns_name[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_returns_name(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_returns_name

    if func is not None:
        return decorate
    return decorate


@guard_returns_name
def use_guard_returns_name(x: int) -> int:
    return x


def guard_calls_other[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_calls_other(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_calls_other

    if func is not None:
        return use_plain(func)
    return decorate


@guard_calls_other
def use_guard_calls_other(x: int) -> int:
    return x


def guard_no_argument[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_no_argument(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_no_argument

    if func is not None:
        return decorate()
    return decorate


@guard_no_argument
def use_guard_no_argument(x: int) -> int:
    return x


def guard_literal[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_literal(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_literal

    if func is not None:
        return decorate(1)
    return decorate


@guard_literal
def use_guard_literal(x: int) -> int:
    return x


def guard_keyword[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_keyword(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_keyword

    if func is not None:
        return decorate(func, k=1)
    return decorate


@guard_keyword
def use_guard_keyword(x: int) -> int:
    return x


def guard_no_return[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_no_return(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_no_return

    if func is not None:
        print(1)
    return decorate


@guard_no_return
def use_guard_no_return(x: int) -> int:
    return x


def guard_two_statements[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_two_statements(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_two_statements

    if func is not None:
        print(1)
        return decorate(func)
    return decorate


@guard_two_statements
def use_guard_two_statements(x: int) -> int:
    return x


def guard_else[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_else(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_else

    if func is not None:
        return decorate(func)
    else:
        print(1)
    return decorate


@guard_else
def use_guard_else(x: int) -> int:
    return x


def guard_is_while[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_guard_is_while(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_guard_is_while

    while func is not None:
        return decorate(func)
    return decorate


@guard_is_while
def use_guard_is_while(x: int) -> int:
    return x


def factory_no_return[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_factory_no_return(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_factory_no_return

    if func is not None:
        return decorate(func)
    print(1)


@factory_no_return
def use_factory_no_return(x: int) -> int:
    return x


def factory_no_def[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    print(1)
    if func is not None:
        return decorate(func)
    return decorate


@factory_no_def
def use_factory_no_def(x: int) -> int:
    return x


def factory_returns_nothing[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_factory_returns_nothing(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_factory_returns_nothing

    if func is not None:
        return decorate(func)
    return


@factory_returns_nothing
def use_factory_returns_nothing(x: int) -> int:
    return x


def default_not_none[**P, R](func: Callable[P, R] | None = print, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_default_not_none(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_default_not_none

    if func is not None:
        return decorate(func)
    return decorate


@default_not_none
def use_default_not_none(x: int) -> int:
    return x


def factory_result_untyped[**P, R](func: Callable[P, R] | None = None, *, n: int = 1):
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_factory_result_untyped(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_factory_result_untyped

    if func is not None:
        return decorate(func)
    return decorate


@factory_result_untyped
def use_factory_result_untyped(x: int) -> int:
    return x


def inner_none[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate() -> Callable[P, R]:
        @wraps(actual)
        def w_inner_none(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_none

    if func is not None:
        return decorate(func)
    return decorate


@inner_none
def use_inner_none(x: int) -> int:
    return x


def inner_two[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R], b: int) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_two(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_two

    if func is not None:
        return decorate(func)
    return decorate


@inner_two
def use_inner_two(x: int) -> int:
    return x


def inner_positional_only[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R], /) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_positional_only(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_positional_only

    if func is not None:
        return decorate(func)
    return decorate


@inner_positional_only
def use_inner_positional_only(x: int) -> int:
    return x


def inner_args[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(*actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_args(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_args

    if func is not None:
        return decorate(func)
    return decorate


@inner_args
def use_inner_args(x: int) -> int:
    return x


def inner_keyword_only[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R], *, k: int = 1) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_keyword_only(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_keyword_only

    if func is not None:
        return decorate(func)
    return decorate


@inner_keyword_only
def use_inner_keyword_only(x: int) -> int:
    return x


def inner_untyped[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_untyped(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_untyped

    if func is not None:
        return decorate(func)
    return decorate


@inner_untyped
def use_inner_untyped(x: int) -> int:
    return x


def inner_swapped[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[R, P]) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_swapped(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_swapped

    if func is not None:
        return decorate(func)
    return decorate


@inner_swapped
def use_inner_swapped(x: int) -> int:
    return x


def inner_result[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> int:
        @wraps(actual)
        def w_inner_result(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_result

    if func is not None:
        return decorate(func)
    return decorate


@inner_result
def use_inner_result(x: int) -> int:
    return x


def inner_wraps_outer[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(func)
        def w_inner_wraps_outer(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return w_inner_wraps_outer

    if func is not None:
        return decorate(func)
    return decorate


@inner_wraps_outer
def use_inner_wraps_outer(x: int) -> int:
    return x


def inner_no_return[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_no_return(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        print(1)

    if func is not None:
        return decorate(func)
    return decorate


@inner_no_return
def use_inner_no_return(x: int) -> int:
    return x


def inner_no_wrapper[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        print(1)
        return w_inner_no_wrapper

    if func is not None:
        return decorate(func)
    return decorate


@inner_no_wrapper
def use_inner_no_wrapper(x: int) -> int:
    return x


def inner_returns_nothing[**P, R](func: Callable[P, R] | None = None, *, n: int = 1) -> Callable[P, R]:
    def decorate(actual: Callable[P, R]) -> Callable[P, R]:
        @wraps(actual)
        def w_inner_returns_nothing(*args: P.args, **kwargs: P.kwargs) -> R:
            return actual(*args, **kwargs)

        return

    if func is not None:
        return decorate(func)
    return decorate


@inner_returns_nothing
def use_inner_returns_nothing(x: int) -> int:
    return x


def __main__() -> int:
    return 0
