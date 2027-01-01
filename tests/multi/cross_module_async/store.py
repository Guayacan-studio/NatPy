from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Protocol


class Entry:
    key: str
    value: int

    def __init__(self, key: str, value: int) -> None:
        self.key = key
        self.value = value


class Store:
    name: str
    entries: dict[str, Entry]

    def __init__(self, name: str) -> None:
        self.name = name
        self.entries = {}

    async def put(self, key: str, value: int = 1, *, twice: bool = False) -> Entry:
        await asyncio.sleep(0)
        e = Entry(key, value * (2 if twice else 1))
        self.entries[key] = e
        return e

    async def get(self, key: str) -> Entry | None:
        return self.entries.get(key)

    async def keys(self) -> AsyncIterator[str]:
        for k in sorted(self.entries):
            await asyncio.sleep(0)
            yield k

    async def owner(self) -> Store:
        return self

    async def __aenter__(self) -> Store:
        await asyncio.sleep(0)
        return self

    async def __aexit__(self, a: object | None, b: object | None, c: object | None) -> None:
        self.entries.clear()


class Loader(Protocol):
    async def load(self, n: int) -> str: ...


async def first[T](xs: AsyncIterator[T], default: T) -> T:
    async for x in xs:
        return x
    return default


async def apply[T, R](f: Callable[[T], Awaitable[R]], x: T) -> R:
    return await f(x)


async def numbers(n: int) -> AsyncIterator[int]:
    for i in range(n):
        yield i


async def load_all(loader: Loader, n: int) -> list[str]:
    return await asyncio.gather(*[loader.load(i) for i in range(n)])
