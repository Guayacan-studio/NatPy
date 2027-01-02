# natpy-test: kind=case expect=run
# summary: exceptions through coroutines -- `await` in every clause of a `try`, context and cause, what is being handled while
#   other tasks run, `return`, `break` and `continue` through a `finally` that awaits, `async with` and what it swallows
# exercises: 03-semantics/async.md §5, §6, §11, 02-runtime-library/exceptions.md
from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator

from test_registry import ITestRegistry

log: list[str] = []


class Broken(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__(f"broken {code}")
        self.code = code


async def fail(code: int, turns: int = 1) -> int:
    for _ in range(turns):
        await asyncio.sleep(0)
    raise Broken(code)


async def ok(n: int) -> int:
    await asyncio.sleep(0)
    return n


async def note(s: str) -> None:
    await asyncio.sleep(0)
    log.append(s)


def taken() -> list[str]:
    out = log[:]
    log.clear()
    return out


async def through(n: int) -> int:
    return await fail(n) + 1


async def clauses() -> None:
    try:
        await through(1)
        assert False
    except Broken as e:
        assert e.code == 1 and await ok(e.code) == 1
        await note(str(e))
    else:
        assert False
    finally:
        await note("finally")
    assert taken() == ["broken 1", "finally"]
    try:
        x = await ok(1)
    except (ValueError, Broken):
        assert False
    else:
        x += await ok(1)
        await note("else")
    assert x == 2 and taken() == ["else"]
    try:
        try:
            await fail(2, 0)
        finally:
            await note("inner")
    except Exception as e:
        await note(type(e).__name__)
    assert taken() == ["inner", "Broken"]


async def chains() -> None:
    try:
        try:
            await fail(1)
        except Broken:
            await ok(0)
            raise ValueError("second")
    except ValueError as e:
        c = e.__context__
        assert isinstance(c, Broken) and c.code == 1 and e.__cause__ is None
    try:
        try:
            await fail(1)
        except Broken as b:
            raise ValueError("second") from await same(b)
    except ValueError as e:
        assert isinstance(e.__cause__, Broken)
    try:
        try:
            await fail(3)
        except Broken:
            await note("again")
            raise
    except Broken as e:
        assert e.code == 3
    try:
        try:
            await fail(4)
        except Broken:
            await fail(5)
    except Broken as e:
        c = e.__context__
        assert e.code == 5 and isinstance(c, Broken) and c.code == 4
    taken()


async def same(b: Broken) -> Broken:
    await asyncio.sleep(0)
    return b


async def handler(code: int, turns: int) -> str:
    """Each task handles an exception of its own while the others run."""
    try:
        await fail(code)
    except Broken:
        for _ in range(turns):
            await asyncio.sleep(0)
        try:
            raise ValueError("new")
        except ValueError as v:
            c = v.__context__
            assert isinstance(c, Broken)
            return f"handled {c.code}"
    return ""


async def separate() -> None:
    got = await asyncio.gather(handler(1, 5), handler(2, 1), handler(3, 3))
    assert got == ["handled 1", "handled 2", "handled 3"]


async def early(kind: int) -> str:
    for i in range(3):
        try:
            await ok(i)
            if kind == 0:
                return await text(f"returned {i}")
            if kind == 1 and i == 1:
                break
            if kind == 2:
                continue
            if kind == 3:
                raise Broken(i)
        except Broken as e:
            return f"handled {e.code}"
        finally:
            await note(f"f{i}")
    else:
        return "else"
    return "broke"


async def text(s: str) -> str:
    await asyncio.sleep(0)
    return s


async def jumps() -> None:
    assert await early(0) == "returned 0" and taken() == ["f0"]
    assert await early(1) == "broke" and taken() == ["f0", "f1"]
    assert await early(2) == "else" and taken() == ["f0", "f1", "f2"]
    assert await early(3) == "handled 0" and taken() == ["f0"]


class Resource:
    name: str
    swallow: bool

    def __init__(self, name: str, swallow: bool = False) -> None:
        self.name = name
        self.swallow = swallow

    async def __aenter__(self) -> Resource:
        await note(f"+{self.name}")
        return self

    async def __aexit__(self, exc_type: object | None, exc: object | None, tb: object | None) -> bool:
        await note(f"-{self.name}" + ("" if exc is None else f" {exc}"))
        return self.swallow


class Quiet:
    async def __aenter__(self) -> int:
        return 7

    async def __aexit__(self, exc_type: object | None, exc: object | None, tb: object | None) -> None:
        pass


async def resource(name: str) -> Resource:
    await asyncio.sleep(0)
    return Resource(name)


async def contexts() -> None:
    async with Resource("a") as a, Resource("b"):
        await note(a.name)
    assert taken() == ["+a", "+b", "a", "-b", "-a"]
    async with Resource("s", True):
        await fail(1)
    assert taken() == ["+s", "-s broken 1"]
    try:
        async with Resource("t"):
            async with Quiet() as n:
                assert n == 7
                raise Broken(n)
    except Broken as e:
        assert e.code == 7
    assert taken() == ["+t", "-t broken 7"]
    async with await resource("r") as r:
        assert r.name == "r"
    for i in range(3):
        async with Resource(str(i)):
            if i == 1:
                break
    assert taken() == ["+r", "-r", "+0", "-0", "+1", "-1"]
    assert await inside() == "value"
    assert taken() == ["+w", "-w"]


async def inside() -> str:
    async with Resource("w"):
        with Plain():
            return await text("value")
    return "swallowed"


class Plain:
    def __enter__(self) -> None:
        pass

    def __exit__(self, exc_type: object | None, exc: object | None, tb: object | None) -> None:
        pass


class Source(ABC):
    @abstractmethod
    def each(self) -> AsyncIterator[int]: ...

    @abstractmethod
    async def one(self) -> int: ...

    async def unfinished(self) -> int:
        raise NotImplementedError


class Three(Source):
    async def each(self) -> AsyncIterator[int]:
        for i in range(3):
            await asyncio.sleep(0)
            yield i

    async def one(self) -> int:
        return 1


async def abstract() -> None:
    s: Source = Three()
    assert [i async for i in s.each()] == [0, 1, 2] and await s.one() == 1
    try:
        await s.unfinished()
        assert False
    except NotImplementedError:
        pass


async def deep(n: int) -> int:
    if n == 0:
        await asyncio.sleep(0)
        raise Broken(n)
    try:
        return await deep(n - 1)
    finally:
        log.append("x")


async def everything() -> None:
    await clauses()
    await chains()
    await separate()
    await jumps()
    await contexts()
    await abstract()
    try:
        await deep(20)
    except Broken:
        assert len(taken()) == 20


def test_exceptions() -> None:
    asyncio.run(everything())
    try:
        asyncio.run(through(9))
        assert False
    except Broken as e:
        assert e.code == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_exceptions, test_exceptions.__name__)
