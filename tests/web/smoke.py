# The program `scons web_smoke` compiles for the browser target (`web-wasm32`) and runs under Node: what a
# WebAssembly build can get wrong without failing to compile -- the exception model every object has to share, the C
# source archived into the stdlib bundle, generators, the in-memory file system, an event loop that the page's drives
# (async.md §14, which CPython has not) -- checked by the program itself. Its last line comes from that loop, after
# `__main__` returned.
from __future__ import annotations

import asyncio
import zlib
from dataclasses import dataclass
from io import open
from typing import Iterator


class Refused(Exception):
    pass


@dataclass
class Point:
    x: int
    y: int


def checked_div(a: int, b: int) -> int:
    if b == 0:
        raise Refused("division by zero")
    return a // b


def unwinding() -> list[str]:
    trail: list[str] = []
    try:
        try:
            checked_div(1, 0)
            trail.append("unreachable")
        finally:
            trail.append("finally")
    except Refused as error:
        trail.append(str(error))
    try:
        [1, 2, 3][7]
    except IndexError:
        trail.append("index")
    try:
        {"a": 1}["b"]
    except KeyError:
        trail.append("key")
    return trail


def squares(limit: int) -> Iterator[int]:
    n = 0
    while n < limit:
        yield n * n
        n += 1


async def turns(n: int) -> int:
    for _ in range(n):
        await asyncio.sleep(0)
    return n


async def tasks() -> None:
    assert await asyncio.gather(turns(3), turns(1)) == [3, 1]
    try:
        async with asyncio.TaskGroup() as group:
            group.create_task(turns(100))
            checked_div(1, 0)
    except ExceptionGroup as errors:
        assert str(errors.exceptions[0]) == "division by zero"


async def on_the_page(loop: asyncio.AbstractEventLoop) -> None:
    start = loop.time()
    await asyncio.sleep(0.02)
    assert loop.time() - start >= 0.015
    done: asyncio.Future[int] = loop.create_future()
    loop.call_later(0.005, lambda: done.set_result(7))
    assert await asyncio.wait_for(done, 5) == 7
    print("web smoke: ok")


def __main__() -> int:
    assert unwinding() == ["finally", "division by zero", "index", "key"]

    assert list(squares(5)) == [0, 1, 4, 9, 16]
    assert sum(squares(10)) == 285

    words = sorted({"pick", "shovel", "lamp", "pick"}, key=lambda word: (len(word), word))
    assert words == ["lamp", "pick", "shovel"]
    counts: dict[str, int] = {}
    for word in "to be or not to be".split():
        counts[word] = counts.get(word, 0) + 1
    assert counts == {"to": 2, "be": 2, "or": 1, "not": 1}
    assert f"{3.14159:.2f}|{42:>5}|{'x' * 3}" == "3.14|   42|xxx"

    assert (1 << 40).bit_length() == 41
    assert (255).bit_count() == 8
    assert (-7) // 2 == -4 and (-7) % 2 == 1

    assert Point(1, 2) == Point(1, 2)
    assert Point(1, 2) != Point(2, 1)

    payload = b"the quick brown fox " * 64
    packed = zlib.compress(payload)
    assert len(packed) < len(payload)
    assert zlib.decompress(packed) == payload
    assert zlib.crc32(b"natpy") == 0x36A4DEB5

    with open("smoke.txt", "w", encoding="utf-8") as handle:
        handle.write("line\n")
    with open("smoke.txt", encoding="utf-8") as handle:
        assert handle.read() == "line\n"

    asyncio.run(tasks())
    try:
        asyncio.run(asyncio.sleep(0.01))
        assert False
    except RuntimeError as error:
        assert "cannot wait" in str(error)
    loop = asyncio.new_event_loop()
    loop.create_task(on_the_page(loop))
    loop.run_hosted()
    print("returned")
    return 0
