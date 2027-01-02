# natpy-test: kind=case expect=run
# summary: the other ways to write what the async fixtures write one way -- `gather` and the abstract classes under their own
#   names or through their modules, `__await__` by delegation to futures and with helpers of its own, handlers that name
#   CancelledError, methods called `gather` and `anext`, results converted to the slot of an `await`, and overrides whose
#   C++ slots differ in parameters as well as in what they give
# exercises: 03-semantics/async.md §2, §3, §4, §7, §10, §11; 03-semantics/function-decorators.md
from __future__ import annotations

import asyncio
import collections.abc
import typing
from abc import ABC, abstractmethod
from asyncio import CancelledError, gather
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from collections.abc import Generator
from typing import Any, Protocol

from natpy import value_type
from dataclasses import dataclass
from test_registry import ITestRegistry

log: list[str] = []


async def give[T](x: T) -> T:
    await asyncio.sleep(0)
    return x


async def typed(x: int) -> typing.Any:
    return x


class Later:
    """Awaited by delegation to a future, which is no call of `__await__`."""

    future: asyncio.Future[int]

    def __init__(self) -> None:
        self.future = asyncio.get_running_loop().create_future()

    def double(self, n: int) -> int:
        return n * 2

    def __await__(self) -> Generator[Any, None, int]:
        def helper(n: int) -> int:
            return n + 1

        async def nested() -> int:
            return 1

        plus = lambda n: n + 100
        yield from asyncio.sleep(0).__await__()
        yield None
        n = yield from self.future
        m = yield from nested().__await__()
        return plus(helper(self.double(n + m)))


class Silent:
    def __await__(self) -> Generator[Any, None, None]:
        yield
        if len(log) == 0:
            return
        log.append("silent")
        return


class Myself:
    """Its coroutine awaits `self`."""

    def __await__(self) -> Generator[Any, None, int]:
        return give(5).__await__()

    async def twice(self) -> int:
        return await self + await self


class Counts:
    """`__anext__` is a plain method that gives an awaitable."""

    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __aiter__(self) -> AsyncIterator[int]:
        return self

    async def step(self) -> int:
        self.n -= 1
        if self.n < 0:
            raise StopAsyncIteration
        return self.n

    async def __anext__(self) -> int:
        return await self.step()


class Down(AsyncIterator[int]):
    """One that names its base."""
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    async def __anext__(self) -> int:
        if self.n == 0:
            raise StopAsyncIteration
        self.n -= 1
        return self.n


async def doubled(x: int | str) -> list[int]:
    """Each overload of it has the loop."""
    return [2 * i async for i in upto(2)]


class Streams:
    def __aiter__(self) -> AsyncGenerator[int, None]:
        return upto(2)


async def upto(n: int) -> AsyncIterator[int]:
    for i in range(n):
        yield i


async def through_modules(a: collections.abc.Awaitable[int], b: typing.Coroutine[Any, Any, int]) -> int:
    return await a + await b


class Harvester:
    """Methods that are called like functions of asyncio and builtins."""

    def gather(self, a: int, b: int) -> int:
        return a + b

    def anext(self, a: int, b: int) -> int:
        return a * b

    def me(self) -> Harvester:
        return self


async def cancelled() -> None:
    me = asyncio.current_task()
    assert me is not None
    for n in range(4):
        me.cancel()
        try:
            if n == 0:
                try:
                    await asyncio.sleep(0)
                except (ValueError, Exception):
                    log.append("never")
            elif n == 1:
                try:
                    await asyncio.sleep(0)
                except (Exception, BaseException):
                    log.append("base")
                    raise
            elif n == 2:
                try:
                    await asyncio.sleep(0)
                except (Exception, CancelledError):
                    log.append("both")
                    raise
            else:
                await asyncio.sleep(0)
        except CancelledError:
            log.append(f"outer {n}")
            me.uncancel()


async def spellings() -> None:
    f = Later()
    f.future.set_result(3)
    assert await f == 109
    await Silent()
    assert await Myself().twice() == 10
    assert [i async for i in Counts(3)] == [2, 1, 0]
    assert [i async for i in Streams()] == [0, 1]
    assert await through_modules(give(1), give(2)) == 3
    assert await gather(give(1), give(2)) == [1, 2]
    assert await asyncio.gather(give(1), give(2), return_exceptions=False) == [1, 2]
    h = Harvester()
    assert [i async for i in Down(3)] == [2, 1, 0] and await doubled(1) == await doubled("") == [0, 2]
    assert h.gather(1, 2) == 3 and h.me().gather(3, 4) == 7 and h.me().anext(3, 4) == 12
    assert await typed(3) == 3
    await cancelled()
    assert log == ["outer 0", "base", "outer 1", "both", "outer 2", "outer 3"]
    a: Awaitable[int] = give(1)
    assert await a == 1 if a else False
    for_loop: list[int] = []
    async for i in await give(Streams()):
        for_loop.append(i)
    async for i in same(upto(3)):  # a call, and not the one that makes the generator
        for_loop.append(i)
    assert for_loop == [0, 1, 0, 1, 2]


def same[T](x: T) -> T:
    return x


# ---- what an `await` gives, at its slot ----


class Listed:
    def __await__(self) -> Generator[Any, None, list[int]]:
        return give([1]).__await__()


class Tagged[K]:
    """Awaiting it gives no type that its argument says."""

    key: K | None = None

    def __await__(self) -> Generator[Any, None, list[int]]:
        return give([2]).__await__()


def empties[T, U = str](*more: U) -> list[T]:
    """Its slot says `T`; nothing says `U` but its default."""
    return []


def open_future[T]() -> asyncio.Future[T]:
    return asyncio.get_running_loop().create_future()


async def slots() -> None:
    fut: asyncio.Future[list[int | None]] = asyncio.get_running_loop().create_future()
    fut.set_result([1])
    a: list[int | None] = await fut
    b: list[int | None] = await give([1, 2])
    c: list[int] = await Listed()
    d: list[int] = await Tagged[str]()
    o: asyncio.Future[int] = open_future()
    o.set_result(4)
    p: asyncio.Future[int] = open_future() if o.done() else open_future()
    p.cancel()
    e: list[int] = empties()
    e.append(1)
    assert e == [1]
    assert a == [1] and b == [1, 2] and c == [1] and d == [2] and await o == 4 and p.cancelled()


# ---- overrides ----


class Animal:
    async def grow(self, by: int) -> Animal:
        return self

    async def feed(self, n: int, *, times: int = 1) -> Animal:
        return self

    async def sound(self, n: int) -> str:
        return "?" * n

    async def maybe(self) -> Animal | None:
        return None

    @staticmethod
    async def kind(n: int) -> str:
        return "animal" * n

    def legs(self) -> int:
        return 0


class Dog(Animal):
    async def grow(self, by: int, slowly: bool = False) -> Dog:
        log.append(f"grow {by} {slowly}")
        return self

    async def feed(self, n: int, *, times: int = 1) -> Dog:
        log.append(f"feed {n} {times}")
        return self

    async def sound(self, n: int, loud: bool = False) -> str:
        return ("W" if loud else "w") * n

    @staticmethod
    async def kind(n: int) -> str:
        return "dog" * n

    def legs(self) -> int:
        return 4


class Feeder:
    async def serve(self, n: int, *, hot: bool = True) -> str:
        return f"serve {n} {hot}"


class Cook(ABC):
    @abstractmethod
    async def serve(self, n: int, *, hot: bool = True) -> str: ...


class Chef(Feeder, Cook):
    async def serve(self, n: int, *, hot: bool = True) -> str:
        return f"chef {n} {hot}"


class Waiter(Feeder, Cook):
    """What one base does is what the other asks for."""


class Gives(Protocol):
    @abstractmethod
    async def each[T](self, x: T) -> T: ...

    async def found(self, n: int) -> str | None: ...

    async def quiet(self) -> None: ...

    async def size(self) -> float: ...


class Giver:
    async def each[T](self, x: T) -> T:
        return x

    async def found(self, n: int) -> str | None:
        return "one" if n == 1 else None

    async def quiet(self) -> None:
        log.append("quiet")

    async def size(self) -> float:
        return 1.5


async def each_of[G: Gives](g: G) -> int:
    await g.quiet()
    a = await g.found(1)
    assert a is not None and a.upper() == "ONE" and await g.found(2) is None and await g.size() == 1.5
    return await g.each(1)


async def overrides() -> None:
    log.clear()
    pets: list[Animal] = [Dog(), Animal()]
    assert [(await p.grow(1)).legs() for p in pets] == [4, 0]
    assert [(await p.feed(2, times=3)).legs() for p in pets] == [4, 0]
    assert [await p.sound(2) for p in pets] == ["ww", "??"]
    assert [await p.maybe() is None for p in pets] == [True, True]
    assert [await p.kind(1) for p in pets] == ["dog", "animal"]
    assert await Dog.kind(2) == "dogdog" and await Animal.kind(1) == "animal"
    assert log == ["grow 1 False", "feed 2 3"]
    assert await each_of(Giver()) == 1 and log[-1] == "quiet"
    w: Cook = Waiter()
    assert await w.serve(3, hot=False) == await Feeder().serve(3, hot=False)
    f: Feeder = Chef()
    c: Cook = Chef()
    assert await f.serve(1) == "chef 1 True" and await c.serve(2, hot=False) == "chef 2 False"


# ---- what gives a subclass, where the class is asked for ----


class Source[T](ABC):
    """It varies with what its methods give, awaited or not."""

    @abstractmethod
    async def get(self, n: int, *more: int, twice: bool = False) -> T: ...

    @abstractmethod
    async def rest(self) -> None: ...

    async def count(self) -> AsyncIterator[int]:
        yield 1
        yield 2


class Kennel(Source[Dog]):
    async def get(self, n: int, *more: int, twice: bool = False) -> Dog:
        log.append(f"get {n} {len(more)} {twice}")
        await asyncio.sleep(0)
        return Dog()

    async def rest(self) -> None:
        log.append("rest")


async def dog() -> Dog:
    await asyncio.sleep(0)
    return Dog()


async def dogs() -> AsyncIterator[Dog]:
    yield Dog()
    yield Dog()


async def from_source(s: Source[Animal]) -> int:
    await s.rest()
    later = s.get(1, 2, 3, twice=True)
    return (await later).legs() + (await s.get(4)).legs() + sum([n async for n in s.count()])


async def awaited_as(a: Awaitable[Animal]) -> int:
    return (await a).legs()


async def given_as(it: AsyncIterator[Animal]) -> int:
    return sum([a.legs() async for a in it])


async def varies() -> None:
    log.clear()
    assert await from_source(Kennel()) == 11
    assert log == ["rest", "get 1 2 True", "get 4 0 False"]
    c: typing.Coroutine[Any, Any, Animal] = dog()
    assert (await c).legs() == 4
    assert await awaited_as(dog()) == 4 and await awaited_as(asyncio.create_task(dog())) == 4
    assert await given_as(dogs()) == 8
    g: AsyncGenerator[Animal, None] = upto_dogs()
    assert (await anext(g)).legs() == 4
    await g.aclose()
    unused: typing.Coroutine[Any, Any, Animal] = dog()
    unused.close()


async def upto_dogs() -> AsyncGenerator[Dog, None]:
    while True:
        yield Dog()


# ---- closures, values and module variables ----


@value_type
@dataclass(frozen=True)
class Money:
    amount: int

    async def added(self, by: int) -> int:
        async def later() -> int:
            await asyncio.sleep(0)
            return self.amount + by

        return await later()

    def adds(self, by: int) -> Awaitable[int]:
        async def later() -> int:
            await asyncio.sleep(0)
            return self.amount + by

        return later()


class Purse:
    """Its coroutines outlive the call that makes them, and the last handle on the purse."""

    coins: list[int]

    def __init__(self, *coins: int) -> None:
        self.coins = [c for c in coins]

    def counts(self, more: list[int]) -> Awaitable[int]:
        async def later() -> int:
            await asyncio.sleep(0)
            return len(self.coins) + len(more)

        return later()

    async def spends(self, n: int) -> int:
        async def later(by: int) -> int:
            await asyncio.sleep(0)
            return self.coins.pop() + by

        first = later(1)
        task = asyncio.create_task(later(n))
        return await first * 100 + await task


shared: Later | None = None
counter: Counts = Counts(4)


async def advance_shared() -> int:
    global counter
    await counter.step()
    counter = Counts(9)
    return await counter.step()


async def peek_shared() -> int:
    return await counter.step()


async def make[T](kind: type[T], x: T) -> str:
    return kind.__name__ + str(x)


async def tells(n: int, m: int) -> None:
    log.append(f"{n} {m}")


class Keeps:
    n: int = 2

    async def told(self, c: bool) -> object | None:
        r: object | None = await tells(self.n, await give(3)) if c else 1
        return r


async def closures() -> None:
    log.clear()
    assert await Money(3).added(4) == 7
    added = Money(3).adds(5)
    counted = Purse(1, 2).counts([3])
    filler = [str(i) for i in range(100)]
    assert await added == 8 and await counted == 3 and len(filler) == 100
    assert await Purse(5, 6).spends(10) == 715
    assert await advance_shared() == 8 and await peek_shared() == 7
    assert await make(int, 3) == "int3"
    assert await Keeps().told(True) is None and await Keeps().told(False) == 1 and log == ["2 3"]


def test_spellings() -> None:
    log.clear()
    asyncio.run(spellings())


def test_slots() -> None:
    asyncio.run(slots())


def test_overrides() -> None:
    asyncio.run(overrides())


def test_varies() -> None:
    asyncio.run(varies())


def test_closures() -> None:
    asyncio.run(closures())


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_spellings, test_spellings.__name__)
    registry.add_test_method(test_slots, test_slots.__name__)
    registry.add_test_method(test_overrides, test_overrides.__name__)
    registry.add_test_method(test_varies, test_varies.__name__)
    registry.add_test_method(test_closures, test_closures.__name__)
