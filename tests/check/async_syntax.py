# Where `await` and its relatives may not stand (async.md §4, §7, §8): what the first pass reports.
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

await asyncio.sleep(0)  # ERR 'await' outside function


async def items() -> AsyncIterator[int]:
    yield 1


def plain() -> None:
    await asyncio.sleep(0)  # ERR 'await' outside async function
    f = lambda: await asyncio.sleep(0)  # ERR 'await' outside async function
    async for i in items():  # ERR 'async for' outside async function
        pass
    async with asyncio.Lock():  # ERR 'async with' outside async function
        pass
    xs = [i async for i in items()]  # ERR asynchronous comprehension outside of an asynchronous function


async def outer() -> None:
    def inner() -> None:
        await asyncio.sleep(0)  # ERR 'await' outside async function

    g = (i async for i in items())  # ERR an asynchronous generator expression is not supported: write an 'async def' that yields, or a list comprehension
    d = (x for x in [1] if await asyncio.sleep(0, x))  # ERR an asynchronous generator expression is not supported: write an 'async def' that yields, or a list comprehension
    e = (x for y in [1] for x in [await asyncio.sleep(0, y)])  # ERR an asynchronous generator expression is not supported: write an 'async def' that yields, or a list comprehension
    k = ([i async for i in items()] for _ in range(2))  # ERR an asynchronous generator expression is not supported: write an 'async def' that yields, or a list comprehension
    h = (await asyncio.sleep(0, i) for i in range(3))  # ERR an asynchronous generator expression is not supported: write an 'async def' that yields, or a list comprehension


async def delegates() -> AsyncIterator[int]:
    yield from [1, 2]  # ERR 'yield from' inside async function


async def returns_and_yields() -> AsyncIterator[int]:
    yield 1
    return 2  # ERR 'return' with value in async generator
