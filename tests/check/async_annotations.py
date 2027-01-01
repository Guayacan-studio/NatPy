# Spellings of the async annotations that say too little, and what `__await__` may do (async.md §2, §4, §7, §10).
from __future__ import annotations

import asyncio
import typing
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator, Awaitable, Coroutine, Generator, Iterable  # ERR cannot import name 'Generator' from 'collections.abc'


async def unsaid():
    pass


async def yields_unsaid():  # ERR 'yields_unsaid' is an async generator: declare what it returns as 'AsyncIterator[T]', T being the type of the values it yields
    yield 1


async def yields_int() -> int:  # ERR 'yields_int' is an async generator: declare what it returns as 'AsyncIterator[T]', T being the type of the values it yields
    yield 1


async def yields_list() -> list[int]:  # ERR 'yields_list' is an async generator: declare what it returns as 'AsyncIterator[T]', T being the type of the values it yields
    yield 1


async def yields_empty() -> AsyncIterator[()]:  # ERR '_async._AsyncGenerator[...]' expects 1 type argument(s), got 0
    yield 1


async def number() -> int:
    return 1


async def items() -> AsyncIterator[int]:
    yield 1


class NoAnnotation:
    def __await__(self):
        yield from asyncio.sleep(0).__await__()


class NoArguments:
    def __await__(self) -> Generator:  # ERR unresolved type name 'Generator'
        yield from asyncio.sleep(0).__await__()


class OtherClass:
    def __await__(self) -> Iterable[int]:
        yield from asyncio.sleep(0).__await__()


class EmptyArguments:
    def __await__(self) -> Generator[()]:  # ERR '__await__' is a generator: declare what it returns as 'Iterator[T]', T being the type of the values it yields
        yield from asyncio.sleep(0).__await__()


class YieldsValue:
    def __await__(self) -> Generator[typing.Any, None, int]:  # ERR '__await__' is an async generator: declare what it returns as 'AsyncIterator[T]', T being the type of the values it yields  # ERR 'YieldsValue.__await__' overrides a method that returns 'Coroutine[int]' and cannot return 'int'
        yield 5
        yield
        return 1


class CallsOther:
    def steps(self) -> int:
        return 1

    def __await__(self) -> Generator[typing.Any, None, int]:
        return self.steps()


class NoItems:
    def __aiter__(self):
        return self

    def __anext__(self):
        return 1


def shorter(a: Coroutine[int], b: AsyncGenerator[int], c: Coroutine[int, int], d: AsyncGenerator[int, None, int]) -> None:  # ERR 'Coroutine[...]' expects 1 type argument(s), got 2  # ERR 'AsyncGenerator[...]' expects 1 type argument(s), got 3
    pass


class AwaitsACall:
    def __await__(self) -> typing.Generator[typing.Any, None, int]:
        yield from number()


class Returns:
    def __await__(self) -> typing.Generator[typing.Any, None, None]:
        return


def aiter(n: int) -> int:
    """Not the builtin one in this module."""
    return n


async def own() -> int:
    return aiter(1)
