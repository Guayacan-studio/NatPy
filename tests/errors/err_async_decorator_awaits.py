# natpy-test: kind=error expect=error error-stage=resolve
# summary: a decorator that awaits what the `async def` it decorates gives
# exercises: 03-semantics/function-decorators.md §3, 03-semantics/async.md §3
# expect-error: decorator 'traced' awaits what it decorates, which is not supported
from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import wraps


def traced[**P, R](f: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
    @wraps(f)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        return await f(*args, **kwargs)

    return wrapper


@traced
async def one() -> int:
    return 1


def __main__() -> int:
    return 0
