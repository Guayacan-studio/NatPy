# natpy-test: kind=error expect=error error-stage=check
# summary: functools.partial rejects, at compile time, every binding it cannot express as a Callable of the remaining positional parameters -- too many or duplicate arguments, an unknown keyword, a parameter unreachable positionally, a generic or *args target, a '*'/'**' spread
# exercises: 03-semantics/functions-and-calls.md §12
# expect-error: partial() binds 4 positional argument(s) but the callable takes 3
# expect-error: partial() got an unexpected keyword argument 'nope'
# expect-error: partial() got multiple values for argument 'a'
# expect-error: parameter 'c' follows a keyword-bound or defaulted parameter
# expect-error: keyword-only parameter 'scale' must be bound by keyword in partial()
# expect-error: partial() cannot bind a function with '*args' or '**kwargs' parameters
# expect-error: partial() needs a plain function, a class, a bound method or a 'Callable'-typed value
# expect-error: partial() cannot bind a '*' spread
# expect-error: partial() cannot bind a '**' spread
from __future__ import annotations
from functools import partial


def three(a: int, b: int, c: int) -> int:
    return a + b + c


def keyword_only(a: int, *, scale: int) -> int:
    return a * scale


def variadic(first: int, *rest: int) -> int:
    return first


def identity[T](value: T) -> T:
    return value


def __main__() -> int:
    xs = [1, 2]
    opts: dict[str, int] = {"a": 1}
    partial(three, 1, 2, 3, 4)
    partial(three, nope=1)
    partial(three, 1, a=2)
    partial(three, b=2)
    partial(keyword_only, 1)
    partial(variadic, 1)
    partial(identity, 1)
    partial(three, *xs)
    partial(three, **opts)
    return 0
