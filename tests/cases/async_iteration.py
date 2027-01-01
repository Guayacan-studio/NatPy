# natpy-test: kind=case expect=run
# summary: `async for` and async comprehensions over async generators and classes of one's own, `aiter`/`anext`, generators
#   closed by `aclose`, by leaving the loop over them and by the end of the loop that runs them
# exercises: 03-semantics/async.md §7, §8
from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, AsyncIterable, AsyncIterator

from test_registry import ITestRegistry

log: list[str] = []


async def count(n: int, pause: bool = True) -> AsyncIterator[int]:
    for i in range(n):
        if pause:
            await asyncio.sleep(0)
        yield i


async def guarded(name: str, n: int) -> AsyncGenerator[str, None]:
    log.append(f"{name} starts")
    try:
        for i in range(n):
            yield f"{name}{i}"
            await asyncio.sleep(0)
    finally:
        await asyncio.sleep(0)
        log.append(f"{name} ends")


async def pairs(names: list[str]) -> AsyncIterator[tuple[str, int]]:
    for s in names:
        yield s, len(s)


async def empty() -> AsyncIterator[int]:
    return
    yield 1


async def chained(n: int) -> AsyncIterator[int]:
    async for x in count(n):
        async for y in count(x, False):
            yield x * 10 + y


async def failing() -> AsyncIterator[int]:
    yield 1
    await asyncio.sleep(0)
    raise ValueError("no more")


async def items[T](xs: list[T]) -> AsyncIterator[T]:
    for x in xs:
        yield x
        await asyncio.sleep(0)


class Countdown:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __aiter__(self) -> AsyncIterator[int]:
        return CountdownIterator(self.n)


class CountdownIterator:
    left: int

    def __init__(self, left: int) -> None:
        self.left = left

    def __aiter__(self) -> AsyncIterator[int]:
        return self

    async def __anext__(self) -> int:
        await asyncio.sleep(0)
        if self.left == 0:
            raise StopAsyncIteration
        self.left -= 1
        return self.left


class Store:
    rows: list[int]

    def __init__(self, rows: list[int]) -> None:
        self.rows = rows

    async def each(self) -> AsyncIterator[int]:
        for r in self.rows:
            await asyncio.sleep(0)
            yield r

    async def __aiter__(self) -> AsyncIterator[int]:
        for r in self.rows:
            yield r


class Doubled(Store):
    async def each(self) -> AsyncIterator[int]:
        async for r in super().each():
            yield r * 2


async def loops() -> None:
    seen: list[int] = []
    async for i in count(4):
        seen.append(i)
    assert seen == [0, 1, 2, 3]
    async for i in Countdown(3):
        seen.append(i)
    else:
        seen.append(99)
    assert seen == [0, 1, 2, 3, 2, 1, 0, 99]
    total = 0
    async for name, size in pairs(["a", "bcd"]):
        total += size
        if name == "a":
            continue
        total *= 10
    assert total == 40
    async for i in empty():
        assert False
    else:
        total = 0
    assert total == 0
    assert [x async for x in chained(4)] == [10, 20, 21, 30, 31, 32]
    async for i in count(10):
        if i == 2:
            break
    else:
        assert False
    assert i == 2
    got = 0
    try:
        async for i in failing():
            got += i
    except ValueError as e:
        assert str(e) == "no more" and got == 1
    async for x in items(["p", "q"]):
        got += len(x)
    assert got == 3


async def methods() -> None:
    stores: list[Store] = [Store([1, 2]), Doubled([1, 2])]
    assert [[r async for r in s.each()] for s in stores] == [[1, 2], [2, 4]]
    assert [r async for r in stores[1]] == [1, 2]


async def comprehensions() -> None:
    assert [i * 2 async for i in count(3)] == [0, 2, 4]
    assert {i % 2 async for i in count(5)} == {0, 1}
    assert {s: n async for s, n in pairs(["x", "yy"])} == {"x": 1, "yy": 2}
    assert [(i, j) async for i in count(2) for j in range(2) if i != j] == [(0, 1), (1, 0)]
    assert [i async for i in Countdown(5) if i % 2] == [3, 1]
    assert [[j async for j in count(i)] for i in range(3)] == [[], [0], [0, 1]]
    assert sum([i async for i in count(4)]) == 6
    assert [i + j for i in range(2) async for j in count(2) if await same(i)] == [0, 1, 1, 2]


async def same(n: int) -> bool:
    await asyncio.sleep(0)
    return True


async def by_hand() -> None:
    it = aiter(count(2))
    assert await anext(it) == 0 and await it.__anext__() == 1
    try:
        await anext(it)
        assert False
    except StopAsyncIteration:
        pass
    assert await anext(it, -1) == -1
    g = guarded("g", 3)
    assert await g.__anext__() == "g0" and await anext(g) == "g1"
    log.clear()
    await g.aclose()
    assert log == ["g ends"]
    assert [x async for x in g] == []
    await g.aclose()
    c = Countdown(1)
    assert await anext(aiter(c)) == 0


async def first(g: AsyncIterable[str]) -> str:
    async for s in g:
        return s
    return ""


async def leaving() -> None:
    log.clear()
    async for s in guarded("b", 5):
        if s == "b1":
            break
    log.append("left")
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert log == ["b starts", "left", "b ends"]
    g = guarded("kept", 3)
    assert await first(g) == "kept0"
    assert [s async for s in g] == ["kept1", "kept2"]
    log.clear()
    assert await one("r") == "r0"
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert log == ["r starts", "r ends"]


async def one(name: str) -> str:
    async for s in guarded(name, 3):
        return s
    return ""


async def interleaved() -> None:
    out: list[str] = []

    async def drain(name: str) -> None:
        async for s in guarded(name, 2):
            out.append(s)

    await asyncio.gather(drain("x"), drain("y"))
    assert out == ["x0", "y0", "x1", "y1"]
    busy = count(3)

    async def pull() -> int:
        return await anext(busy)

    rs = await asyncio.gather(pull(), pull(), return_exceptions=True)
    assert rs[0] == 0 and isinstance(rs[1], RuntimeError)
    assert str(rs[1]) == "anext(): asynchronous generator is already running"


async def everything() -> None:
    await loops()
    await methods()
    await comprehensions()
    await by_hand()
    await leaving()
    await interleaved()


def test_iteration() -> None:
    asyncio.run(everything())


async def left_open() -> None:
    g = guarded("open", 3)
    kept.append(g)
    assert await anext(g) == "open0"


kept: list[AsyncGenerator[str, None]] = []


def test_closed_at_the_end() -> None:
    log.clear()
    asyncio.run(left_open())
    assert log == ["open starts", "open ends"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_iteration, test_iteration.__name__)
    registry.add_test_method(test_closed_at_the_end, test_closed_at_the_end.__name__)
