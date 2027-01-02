# natpy-test: kind=case expect=run
# summary: `async def` in every form a function has -- parameters of every kind, methods, overrides, `super()`, static and
#   class methods, properties that give coroutines, value types, generics, protocols, overloads, closures -- and what may
#   be done with the coroutine besides awaiting it
# exercises: 03-semantics/async.md §3, §4
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable, Coroutine, Generator
from dataclasses import dataclass
from typing import Any, Protocol, overload, runtime_checkable

from natpy import value_type
from test_registry import ITestRegistry

events: list[str] = []
counter: int = 0


async def nothing() -> None:
    pass


async def documented() -> None:
    """Only a docstring."""


async def add(a: int, b: int = 2, *, c: int = 3, d: int = 4) -> int:
    await asyncio.sleep(0)
    return a * 1000 + b * 100 + c * 10 + d


async def collect(first: str, *rest: int, **named: int) -> str:
    await asyncio.sleep(0)
    return first + str(sum(rest)) + ",".join(sorted(named))


async def append(item: int, to: list[int] | None = None) -> list[int]:
    out = [] if to is None else to
    await asyncio.sleep(0)
    out.append(item)
    return out


async def find(items: dict[str, int], key: str) -> int | None:
    await asyncio.sleep(0)
    return items.get(key)


async def bump() -> int:
    global counter
    before = counter
    await asyncio.sleep(0)
    counter = before + 1
    return counter


async def factorial(n: int) -> int:
    return 1 if n <= 1 else n * await factorial(n - 1)


async def even(n: int) -> bool:
    return True if n == 0 else await odd(n - 1)


async def odd(n: int) -> bool:
    if n % 10 == 0:
        await asyncio.sleep(0)
    return False if n == 0 else await even(n - 1)


async def rebinds(n: int, s: str) -> str:
    n += 1
    s = s + str(n)
    await asyncio.sleep(0)
    n *= 2
    return s + str(n)


async def functions() -> None:
    await nothing()
    await documented()
    assert await add(1) == 1234 and await add(1, 5, d=6, c=7) == 1576 and await add(b=1, a=2) == 2134
    assert await collect("x", 1, 2, k=1, j=2) == "x3j,k" and await collect("y") == "y0"
    assert await append(1) == [1] and await append(2, [5]) == [5, 2]
    assert await find({"a": 1}, "a") == 1 and await find({"a": 1}, "b") is None
    found = await find({"a": 1}, "a")
    assert found is not None and found + 1 == 2
    assert await bump() == 1 and await bump() == 2 and counter == 2
    assert await factorial(10) == 3628800
    assert await even(50) and not await even(51)
    assert await rebinds(1, "s") == "s24"


class Shape(ABC):
    def __init__(self, name: str) -> None:
        self.name = name

    name: str

    @abstractmethod
    async def area(self) -> float: ...

    async def describe(self) -> str:
        await asyncio.sleep(0)
        return f"{self.name} {await self.area()}"

    @staticmethod
    async def unit(n: int) -> int:
        await asyncio.sleep(0)
        return n

    @classmethod
    async def named(cls, n: str) -> str:
        await asyncio.sleep(0)
        return await cls.unit_name() + n

    @classmethod
    async def unit_name(cls) -> str:
        return "Shape"

    async def __call__(self, x: int) -> int:
        return x + len(self.name)


class Square(Shape):
    side: float

    def __init__(self, side: float) -> None:
        super().__init__("square")
        self.side = side

    async def area(self) -> float:
        await asyncio.sleep(0)
        return self.side * self.side


class Tall(Square):
    async def area(self) -> float:
        return await super().area() * 2

    async def describe(self) -> str:
        return "tall " + await super().describe()


@value_type
@dataclass(frozen=True)
class Point:
    x: int
    y: int

    async def moved(self, dx: int) -> Point:
        await asyncio.sleep(0)
        return Point(self.x + dx, self.y)


@dataclass
class Account:
    balance: int = 0

    async def deposit(self, n: int) -> Account:
        await asyncio.sleep(0)
        self.balance += n
        return self

    def lazily(self, n: int) -> Coroutine[Any, Any, Account]:
        return self.deposit(n)


def make(n: int) -> Account:
    return Account(n)


async def classes() -> None:
    shapes: list[Shape] = [Square(2.0), Tall(3.0)]
    assert [await s.describe() for s in shapes] == ["square 4.0", "tall square 18.0"]
    assert await Shape.unit(3) == 3 and await Square(1).unit(4) == 4
    assert await Shape.named("!") == "Shape!"
    assert await shapes[0](1) == 7
    assert await Square.describe(Square(1.0)) == "square 1.0"
    p = Point(1, 2)
    assert await p.moved(5) == Point(6, 2) and await (await Point(0, 0).moved(1)).moved(2) == Point(3, 0)
    # The receiver is a temporary that only the coroutine holds.
    assert (await make(1).deposit(2)).balance == 3
    a = Account()
    assert (await (await a.deposit(1)).deposit(2)).balance == 3 and a.balance == 3
    assert await a.lazily(4) is a and a.balance == 7


async def wrap[T](x: T) -> list[T]:
    await asyncio.sleep(0)
    return [x]


async def twice[T](f: Callable[[T], Awaitable[T]], x: T) -> T:
    return await f(await f(x))


class Cell[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    async def get(self) -> T:
        await asyncio.sleep(0)
        return self.value

    async def pair[U](self, other: U) -> tuple[T, U]:
        await asyncio.sleep(0)
        return self.value, other


class Loud(Cell[str]):
    async def get(self) -> str:
        return (await super().get()).upper()


async def generics() -> None:
    assert await wrap(1) == [1] and await wrap("s") == ["s"]
    assert await wrap(Point(1, 1)) == [Point(1, 1)]

    async def inc(n: int) -> int:
        await asyncio.sleep(0)
        return n + 1

    assert await twice(inc, 1) == 3
    c: Cell[str] = Loud("abc")
    assert await c.get() == "ABC" and await c.pair(3) == ("abc", 3) and await Cell(2.5).get() == 2.5


@runtime_checkable
class Reader(Protocol):
    async def read(self, n: int) -> str: ...


class Fixed(Reader):
    async def read(self, n: int) -> str:
        await asyncio.sleep(0)
        return "abcdef"[:n]


class Other(Reader):
    async def read(self, n: int) -> str:
        return "z" * n


async def read_all(rs: list[Reader]) -> str:
    return "".join([await r.read(i + 1) for i, r in enumerate(rs)])


async def read_as[R: Reader](r: R) -> str:
    return await r.read(2)


@overload
async def show(x: int) -> str: ...
@overload
async def show(x: str) -> str: ...
async def show(x: int | str) -> str:
    await asyncio.sleep(0)
    return "int " + str(x) if isinstance(x, int) else "str " + x


async def protocols() -> None:
    assert await read_all([Fixed(), Other(), Fixed()]) == "azzabc"
    assert await read_as(Fixed()) == "ab"
    assert await show(1) == "int 1" and await show("a") == "str a"


async def log_event(s: str) -> str:
    events.append(s)
    await asyncio.sleep(0)
    return s


async def closures() -> None:
    base = 10
    names: list[str] = []

    async def inner(n: int, scale: int = 2) -> int:
        names.append(f"i{n}")
        await asyncio.sleep(0)
        return base + n * scale

    async def quiet() -> None:
        names.append("quiet")

    async def deep(n: int) -> int:
        async def deeper(m: int) -> int:
            return await inner(m) + n

        return await deeper(1) + await deeper(2)

    assert await inner(1) == 12 and await inner(2, scale=3) == 16
    await quiet()
    assert await deep(100) == 226
    assert names == ["i1", "i2", "quiet", "i1", "i2"]
    fs: list[Callable[[int], Awaitable[int]]] = [inner_of(k) for k in range(3)]
    assert [await f(1) for f in fs] == [1, 2, 3]
    g: Callable[[str], Coroutine[Any, Any, str]] = log_event
    assert await g("called") == "called"
    pick: Callable[[str], Awaitable[str]] | None = log_event if base > 5 else None
    assert pick is not None and await pick("picked") == "picked"


def inner_of(k: int) -> Callable[[int], Awaitable[int]]:
    async def f(n: int) -> int:
        await asyncio.sleep(0)
        return n + k

    return f


class Counter:
    n: int = 0

    def starter(self) -> Callable[[], Awaitable[int]]:
        async def step() -> int:
            await asyncio.sleep(0)
            self.n += 1
            return self.n

        return step


async def objects() -> None:
    events.clear()
    c = log_event("later")
    assert events == []  # a call runs nothing
    assert await c == "later" and events == ["later"]
    try:
        await c
        assert False
    except RuntimeError as e:
        assert str(e) == "cannot reuse already awaited coroutine"
    cs = [log_event(str(i)) for i in range(3)]
    assert events == ["later"]
    assert [await x for x in reversed(cs)] == ["2", "1", "0"]
    waiting: Awaitable[str] = log_event("as awaitable")
    assert await waiting == "as awaitable"
    unused = log_event("never")
    unused.close()
    assert "never" not in events
    maybe: Coroutine[Any, Any, str] | None = log_event("maybe") if len(events) > 2 else None
    assert maybe is not None and await maybe == "maybe"
    step = Counter().starter()
    assert await step() == 1 and await step() == 2


class Ready:
    """An awaitable of its own."""

    def __init__(self, n: int) -> None:
        self.n = n

    n: int

    def __await__(self) -> Generator[Any, None, int]:
        yield from asyncio.sleep(0).__await__()
        return self.n


class Delegating:
    def __await__(self) -> Generator[Any, None, str]:
        return log_event("delegated").__await__()


class Turn:
    def __await__(self) -> Generator[None, None, None]:
        yield


async def awaitables() -> None:
    assert await Ready(5) == 5
    assert await Delegating() == "delegated"
    await Turn()
    xs: list[Awaitable[int]] = [Ready(1), add(1), asyncio.ensure_future(add(2))]
    assert [await x for x in xs] == [1, 1234, 2234]


async def everything() -> None:
    await functions()
    await classes()
    await generics()
    await protocols()
    await closures()
    await objects()
    await awaitables()


def test_functions() -> None:
    asyncio.run(everything())


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_functions, test_functions.__name__)
