# natpy-test: kind=error expect=error error-stage=resolve
# summary: an `async def` as the wrapper of a decorator
# exercises: 03-semantics/function-decorators.md §3, 03-semantics/async.md §3
# expect-error: decorator wrapper 'wrapper' cannot be an 'async def'
from __future__ import annotations

from collections.abc import Callable
from functools import wraps


def traced[**P, R](f: Callable[P, R]) -> Callable[P, R]:
    @wraps(f)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return f(*args, **kwargs)

    return wrapper


@traced
async def one() -> int:
    return 1


def __main__() -> int:
    return 0
