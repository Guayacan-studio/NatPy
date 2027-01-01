# natpy-test: kind=case expect=run
# summary: overrides of async methods whose result is another type than the base's -- a subclass, a `float` given as an `int`,
#   a value in an `object` or a nullable -- called through the base, the subclass and an interface; the same of `__enter__`
# exercises: 03-semantics/async.md §3, 01-type-system/classes-inheritance.md §5
from __future__ import annotations

import asyncio
import functools
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from dataclasses import dataclass

from test_registry import ITestRegistry


class Base:
    def name(self) -> str:
        return "base"

    async def same(self) -> Base:
        await asyncio.sleep(0)
        return self

    async def maybe(self, n: int) -> Base | None:
        return None if n == 0 else self

    async def value(self) -> object:
        return "base"

    async def number(self, n: int = 1, *, k: int = 2) -> float:
        return n + k + 0.5

    async def optional(self) -> int | None:
        return None

    async def __aenter__(self) -> Base:
        return self

    async def __aexit__(self, a: object | None, b: object | None, c: object | None) -> None:
        pass


class Derived(Base):
    async def same(self) -> Derived:
        await asyncio.sleep(0)
        return self

    async def maybe(self, n: int) -> Derived:
        return self

    async def value(self) -> int:
        await asyncio.sleep(0)
        return 7

    async def number(self, n: int = 1, *, k: int = 2) -> float:
        return n * k

    async def optional(self) -> int:
        return 9

    async def __aenter__(self) -> Derived:
        return self

    def name(self) -> str:
        return "derived"

    def only(self) -> str:
        return "only"


class Last(Derived):
    async def same(self) -> Last:
        first = await super().same()
        assert first is self
        return self

    async def value(self) -> int:
        return 1 + await super().value()

    def name(self) -> str:
        return "last"


async def through_base(b: Base) -> str:
    async with b as x:
        m = await b.maybe(0)
        n = await b.number(3, k=4)
        return f"{x.name()} {(await b.same()).name()} {m.name() if m is not None else None} {await b.value()} {n + 0.0} {await b.optional()}"


async def overrides() -> None:
    assert await through_base(Base()) == "base base None base 7.5 None"
    assert await through_base(Derived()) == "derived derived derived 7 12.0 9"
    assert await through_base(Last()) == "last last last 8 12.0 9"
    d = Derived()
    assert (await d.same()).only() == "only" and await d.value() + 1 == 8
    async with Last() as x:
        assert x.only() == "only"
    bases: list[Base] = [Base(), Derived(), Last()]
    got = await asyncio.gather(*[b.same() for b in bases])
    assert [g.name() for g in got] == ["base", "derived", "last"]
    c = bases[2].value()  # a coroutine of the base's type
    assert str(await c) == "8"
    bound = bases[1].optional
    assert await bound() == 9


class Files:
    def __enter__(self) -> Files:
        return self

    def __exit__(self, a: object | None, b: object | None, c: object | None) -> None:
        pass


class Logs(Files):
    def __enter__(self) -> Logs:
        return self

    def line(self) -> int:
        return 3


class Source(ABC):
    @abstractmethod
    async def read(self) -> object: ...

    @abstractmethod
    def each(self) -> AsyncIterator[int]: ...


class Sink(ABC):
    @abstractmethod
    async def write(self, s: str) -> float: ...


class Both(Source, Sink):
    n: int

    def __init__(self) -> None:
        self.n = 0

    async def read(self) -> str:
        await asyncio.sleep(0)
        return "read"

    async def write(self, s: str) -> float:
        self.n += len(s)
        return self.n

    async def each(self) -> AsyncGenerator[int, None]:
        yield self.n
        yield self.n + 1


async def interfaces() -> None:
    b = Both()
    source: Source = b
    sink: Sink = b
    assert str(await source.read()) == "read" and (await b.read()).upper() == "READ"
    assert await sink.write("abc") == 3 and await b.write("d") == 4
    assert [n async for n in source.each()] == [4, 5]
    with Logs() as logs:
        assert logs.line() == 3
    files: Files = Logs()
    with files as f:
        assert f is files


calls: list[str] = []


def logged[**P, R](f: Callable[P, R]) -> Callable[P, R]:
    @functools.wraps(f)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        calls.append("called")
        return f(*args, **kwargs)

    return wrapper


@logged
async def decorated(a: int, b: str) -> str:
    await asyncio.sleep(0)
    calls.append(b)
    return b * a


@dataclass
class Point:
    x: int
    y: int

    async def shifted(self, by: int) -> Point:
        await asyncio.sleep(0)
        return Point(self.x + by, self.y + by)


async def point(x: int, y: int) -> Point:
    await asyncio.sleep(0)
    return Point(x, y)


async def matched(x: int) -> str:
    match await (await point(x, x + 1)).shifted(1):
        case Point(1, y):
            return await decorated(1, f"one {y}")
        case Point(a, b) if a + b > await limit(10):
            return f"big {a}"
        case _:
            return "other"


async def limit(n: int) -> int:
    await asyncio.sleep(0)
    return n


async def forms() -> None:
    assert await decorated(2, "ab") == "abab" and calls == ["called", "ab"]
    assert [await matched(i) for i in (0, 1, 7)] == ["one 2", "other", "big 8"]
    jobs: dict[str, Callable[[], Awaitable[int]]] = {"a": lambda: limit(1), "b": lambda: limit(2)}
    assert [await jobs[k]() for k in sorted(jobs)] == [1, 2]
    coroutine = limit(3)
    assert await coroutine == 3
    try:
        await coroutine
        assert False
    except RuntimeError as e:
        assert str(e) == "cannot reuse already awaited coroutine"


async def everything() -> None:
    await overrides()
    await interfaces()
    await forms()


def test_overrides() -> None:
    asyncio.run(everything())


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_overrides, test_overrides.__name__)
