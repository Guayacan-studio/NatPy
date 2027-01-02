from __future__ import annotations

import asyncio

import kinds
import store
from kinds import Logged
from store import Store, apply, first, numbers


async def fill(s: Store) -> int:
    await s.put("b", 2)
    await s.put("a")
    e = await s.put("c", 3, twice=True)
    return e.value


async def length(s: str) -> int:
    await asyncio.sleep(0)
    return len(s)


async def main() -> None:
    async with Store("plain") as s:
        assert await fill(s) == 6
        assert [k async for k in s.keys()] == ["a", "b", "c"]
        e = await s.get("b")
        assert e is not None and e.value == 2 and await s.get("z") is None
        assert await first(s.keys(), "none") == "a"
    assert len(s.entries) == 0 and await first(s.keys(), "none") == "none"
    logged = Logged("logged")
    assert await fill(logged) == 206 and logged.log == ["b", "a", "c"]
    assert (await logged.owner()).log is logged.log
    base: store.Store = logged
    assert (await base.owner()).name == "logged" and kinds.pending(base) is None
    assert await apply(length, "four") == 4 and await store.apply(length, "") == 0
    assert sum([n async for n in numbers(5)]) == 10
    assert await first(store.numbers(0), -1) == -1
    assert await store.load_all(kinds.Names(), 3) == ["n0", "n1", "n2"]
    task = asyncio.create_task(store.first(numbers(3), 9))
    assert await task == 0


def __main__() -> int:
    asyncio.run(main())
    print("ok")
    return 0
