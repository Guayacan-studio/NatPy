# What the checker says of coroutines, awaitables and async methods (async.md).
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Iterator

import cython


async def number() -> int:
    return 1


async def text() -> str:
    return 1  # ERR 'int' is not assignable to 'str'


async def nothing() -> None:
    pass


def plain() -> int:
    return 1


def counted() -> Iterator[int]:
    yield 1


async def awaits(raw: cython.int) -> None:
    n: str = await number()  # ERR 'int' is not assignable to 'str'
    await plain()  # ERR 'int' is not awaitable: it has no '__await__'
    await 3  # ERR 'int' is not awaitable
    await counted()  # ERR 'Generator[int]' is not awaitable
    await raw  # ERR 'cython.int' is not awaitable
    await None  # ERR None cannot be awaited
    number()  # ERR this coroutine is never awaited
    nothing()  # ERR this coroutine is never awaited
    m = number() + 1  # ERR no matching operator overload
    if number():  # ERR a coroutine is always true
        pass
    c = number() if n else None
    await c  # ERR 'Coroutine[int] | None' may be None here
    x = await nothing()
    f: Callable[[], int] = number  # ERR 'Coroutine[int]' does not convert to 'int'
    (await number()).upper()  # ERR 'int' object has no attribute 'upper'


async def loops() -> None:
    async for i in [1, 2]:  # ERR 'async for' needs an object with an '__aiter__'
        pass
    for j in numbers():  # ERR 'AsyncGenerator[int]' object is not iterable
        pass
    xs = [k async for k in range(3)]  # ERR 'async for' needs an object with an '__aiter__'


async def numbers() -> AsyncIterator[int]:
    yield 1
    yield "a"  # ERR 'str' is not assignable to 'int'


class Manager:
    def __enter__(self) -> None:
        pass

    def __exit__(self, a: object | None, b: object | None, c: object | None) -> None:
        pass


class AsyncManager:
    async def __aenter__(self) -> None:
        pass

    async def __aexit__(self, a: object | None, b: object | None, c: object | None) -> None:
        pass


async def managers() -> None:
    async with Manager():  # ERR no attribute '__aenter__'  # ERR must declare both '__aenter__' and '__aexit__'  # ERR no attribute '__aexit__'  # ERR no attribute '__aexit__'
        pass
    with AsyncManager():  # ERR no attribute '__enter__'  # ERR must declare both '__enter__' and '__exit__'  # ERR no attribute '__exit__'  # ERR no attribute '__exit__'
        pass


async def gathers(both: bool) -> None:
    a, b = await asyncio.gather(number(), number(), return_exceptions=both)  # ERR write True or False here  # ERR cannot unpack a value whose type is not known
    await asyncio.gather(number(), 3)  # ERR 'int' is not assignable to 'Awaitable[int]'
    await asyncio.gather(number(), text(), number(), number(), number(), number(), number(), number(), number())  # ERR at most 8
