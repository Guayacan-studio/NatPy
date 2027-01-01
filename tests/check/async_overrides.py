# Overrides of async methods, and where an `async def` may not stand (async.md §3).
from __future__ import annotations

from functools import lru_cache


class A:
    async def f(self) -> int:
        return 1

    def g(self) -> int:
        return 1

    async def h(self) -> A:
        return self


class B(A):
    def f(self) -> int:  # ERR overrides an async method and must be an 'async def' too
        return 1


class C(A):
    async def f(self) -> str:  # ERR cannot return 'str'
        return ""

    async def g(self) -> int:  # ERR cannot return
        return 1


class D(A):
    async def h(self) -> D:
        return self


class E:
    async def __init__(self) -> None:  # ERR '__init__' cannot be an 'async def'
        pass

    async def __del__(self) -> None:  # ERR '__del__' cannot be an 'async def'
        pass


@lru_cache
async def cached(n: int) -> int:  # ERR a coroutine can be awaited once, so it cannot be cached
    return n


async def no_iterator() -> int:  # ERR declare what it returns as 'AsyncIterator[T]'
    yield 1
