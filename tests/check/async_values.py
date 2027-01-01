# What `async for`, `gather` and the slots of an `await` say of a value that does not fit (async.md §4, §7, §10), and how
# coroutines and what holds them vary with the type they give.
from __future__ import annotations

import asyncio
import collections.abc
from abc import ABC, abstractmethod
from asyncio import gather
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator, Awaitable, Coroutine, Iterator
from typing import Any, Generator


class Animal:
    pass


class Dog(Animal):
    pass


async def number() -> int:
    return 1


async def same[T](x: T) -> T:
    return x


async def numbers() -> AsyncIterator[int]:
    yield 1


def plain() -> Iterator[int]:
    yield 1


def coroutines() -> Iterator[Awaitable[int]]:
    yield number()


async def animal() -> Animal:
    return Animal()


async def animals() -> AsyncIterator[Animal]:
    yield Animal()


async def checks(a: Awaitable[int], g: collections.abc.AsyncIterator[int], n: AsyncIterator[int] | None) -> None:
    if a:
        pass
    async for i in n:  # ERR 'async for' needs an object with an '__aiter__', and 'AsyncIterator[int] | None' has none
        pass
    async for i in None:  # ERR 'async for' needs an object with an '__aiter__', and 'None' has none
        pass
    async for i in unknown:  # ERR name 'unknown' is not defined
        pass
    async for i in numbers:  # ERR 'async for' needs an object with an '__aiter__'
        pass
    async for i in plain():  # ERR 'async for' needs an object with an '__aiter__', and 'Generator[int]' has none
        pass
    async for i in unknown():  # ERR name 'unknown' is not defined
        pass
    async for i in (x for x in [1]):  # ERR 'async for' needs an object with an '__aiter__', and 'list[int]' has none
        pass
    xs = [i async for i in unknown()]  # ERR name 'unknown' is not defined
    await (x for x in [1])  # ERR 'list[int]' is not awaitable: it has no '__await__'
    await asyncio.gather(number(), number(), return_exceptions=1)  # ERR 'return_exceptions' decides the type of the result: write True or False here
    await asyncio.gather(number(), wrong=True)  # ERR unknown keyword argument 'wrong'; 'gather' has no parameter of that name
    await asyncio.gather(number(), unknown)  # ERR name 'unknown' is not defined
    await asyncio.gather(number(), number() if a is g else None)  # ERR argument may be None: 'Coroutine[int] | None' passed to non-nullable parameter '*aws' of type 'Awaitable[T]' (narrow it with 'is not None' first, or declare the parameter nullable)
    await asyncio.gather(number(), coroutines())  # ERR incompatible type: a generator of 'Awaitable[int]' is not assignable to 'Awaitable[int]' (a generator is only an Iterable)
    await asyncio.gather(number(), (x for x in [1]))  # ERR incompatible type: 'list[int]' is not assignable to 'Awaitable[int]'

    async def inner() -> Unknown:  # ERR unresolved type name 'Unknown'  # ERR unresolved type name 'Unknown'
        pass
    try:
        pass
    except EncodingWarning:  # ERR 'EncodingWarning' is not supported by NatPy: the warnings machinery is not provided
        pass
    except Undefined:  # ERR an 'except' clause may only name an exception class
        pass


def one_or_other(x: int | str) -> list[int] | None:
    return None


async def late(x: int | str) -> None:
    await asyncio.gather(same(x), number())  # ERR this 'gather' gives a list in one overload of the function and a tuple in another: gather in a function of each overload


async def more(x: int, y: bool) -> None:
    e: asyncio.Future[list[int]] = asyncio.get_running_loop().create_future(1)  # ERR too many positional arguments to 'create_future': expected at most 0, got 1
    z: list[str] = await number()  # ERR incompatible type: 'int' is not assignable to 'list[str]'
    f: asyncio.Future[str] = asyncio.Event()  # ERR incompatible type: 'Event' is not assignable to 'Future[str]'
    r = (await gather(number(), return_exceptions=False))[0]
    r.upper()  # ERR 'int' object has no attribute 'upper'


def future_of[T: Animal]() -> asyncio.Future[T]:
    raise NotImplementedError


def futures_of[T]() -> asyncio.Future[list[T]]:
    raise NotImplementedError


def generated[T]() -> collections.abc.Iterator[T]:
    raise NotImplementedError


async def open_types() -> None:
    a: asyncio.Future[int] = future_of()  # ERR cannot convert 'Future[T]' to 'Future[int]': type parameter 'T' of 'Future' is invariant: 'T' does not exactly match 'int'
    b: asyncio.Future[int] = futures_of()  # ERR cannot convert 'Future[list[T]]' to 'Future[int]': type parameter 'T' of 'Future' is invariant: 'list[T]' does not exactly match 'int'
    c: list[int] = asyncio.get_running_loop().create_future()  # ERR incompatible type: 'Future[T]' is not assignable to 'list[int]'
    d: list[int] = await unknown()  # ERR name 'unknown' is not defined
    await unknown  # ERR name 'unknown' is not defined
    e: list[int] = await number  # ERR a function is not awaitable: call it and await what it gives
    f: list[int] = generated()  # ERR incompatible type: '_Iterator[T]' is not assignable to 'list[int]'


class Box[T](ABC):
    @abstractmethod
    async def get(self) -> T: ...


async def varies(b: Box[int], g: Box[Animal], h: Box[Dog]) -> None:
    a: Awaitable[str] = number()  # ERR cannot convert 'Coroutine[int]' to 'Awaitable[str]': type parameter 'T' of 'Awaitable': value type 'int' cannot be narrowed to 'str' -- only 'object' is a valid erasure target for a value type
    c: Coroutine[Any, Any, str] = number()  # ERR cannot convert 'Coroutine[int]' to 'Coroutine[str]': type parameter 'T' of 'Coroutine': value type 'int' cannot be narrowed to 'str' -- only 'object' is a valid erasure target for a value type
    d: AsyncIterator[str] = numbers()  # ERR cannot convert 'AsyncGenerator[int]' to 'AsyncIterator[str]': type parameter 'T' of 'AsyncIterator': value type 'int' cannot be narrowed to 'str' -- only 'object' is a valid erasure target for a value type
    e: AsyncGenerator[Dog, None] = animals()  # ERR cannot convert 'AsyncGenerator[Animal]' to 'AsyncGenerator[Dog]': type parameter 'T' of 'AsyncGenerator': 'Animal' does not convert to 'Dog'
    f: AsyncIterable[Dog] = animals()  # ERR cannot convert 'AsyncGenerator[Animal]' to 'AsyncIterable[Dog]': type parameter 'T' of 'AsyncIterable': 'Animal' does not convert to 'Dog'
    i: Awaitable[Dog] = animal()  # ERR cannot convert 'Coroutine[Animal]' to 'Awaitable[Dog]': type parameter 'T' of 'Awaitable': 'Animal' does not convert to 'Dog'
    j: Box[str] = b  # ERR cannot convert 'Box[int]' to 'Box[str]': type parameter 'T' of 'Box': value type 'int' cannot be narrowed to 'str' -- only 'object' is a valid erasure target for a value type
    k: Box[Dog] = g  # ERR cannot convert 'Box[Animal]' to 'Box[Dog]': type parameter 'T' of 'Box': 'Animal' does not convert to 'Dog'
    l: Coroutine[Any, Any, Dog] = animal()  # ERR cannot convert 'Coroutine[Animal]' to 'Coroutine[Dog]': type parameter 'T' of 'Coroutine': 'Animal' does not convert to 'Dog'
    m: Box[Animal] = h


class ReturnsACall:
    def __await__(self) -> Generator[Any, None, int]:
        return number()  # ERR incompatible type: 'Coroutine[int]' is not assignable to 'int'


class PassesAnArgument:
    def __await__(self) -> Generator[Any, None, None]:
        return asyncio.sleep(0).__await__(1)  # ERR too many positional arguments to '__await__': expected at most 0, got 1  # ERR incompatible type: 'Coroutine[None]' is not assignable to 'None'


async def generator_expressions(xs: list[int]) -> None:
    a = (x for x in await asyncio.sleep(0, xs))  # its first iterable is evaluated where it is written
    b = ((lambda: 1)() for x in xs)
