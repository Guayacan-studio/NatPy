# natpy-test: kind=case expect=run
# summary: the order in which tasks run, `gather`, `wait`, `as_completed`, `shield`, futures and their callbacks, names and
#   the sets of tasks, `call_soon`, `call_later` and `call_at`, and a loop run by hand
# exercises: 03-semantics/async.md §9, §10
from __future__ import annotations

import asyncio
from asyncio import FIRST_COMPLETED, FIRST_EXCEPTION

from test_registry import ITestRegistry

log: list[str] = []


def taken() -> list[str]:
    out = log[:]
    log.clear()
    return out


async def steps(name: str, n: int) -> str:
    for i in range(n):
        log.append(f"{name}{i}")
        await asyncio.sleep(0)
    log.append(f"{name}.")
    return name


async def fail(name: str, n: int = 1) -> str:
    await steps(name, n)
    raise ValueError(name)


async def order() -> None:
    a = asyncio.create_task(steps("a", 3))
    b = asyncio.create_task(steps("b", 1))
    log.append("made")
    assert not a.done()
    assert await b == "b"
    log.append("b done")
    assert await a == "a" and a.done() and a.result() == "a" and a.exception() is None
    assert taken() == ["made", "a0", "b0", "a1", "b.", "a2", "b done", "a."]
    # A task that is awaited at once still takes its turn; a coroutine runs in place.
    other = asyncio.create_task(steps("o", 1))
    await steps("m", 1)
    log.append("m done")
    await other
    assert taken() == ["m0", "o0", "m.", "m done", "o."]
    # Tasks made by tasks go to the end of the line.

    async def parent(name: str) -> None:
        child = asyncio.create_task(steps(name + "c", 1))
        log.append(name)
        await child
        log.append(name + " end")

    await asyncio.gather(parent("p"), parent("q"))
    assert taken() == ["p", "q", "pc0", "qc0", "pc.", "qc.", "p end", "q end"]


async def gathers() -> None:
    assert await asyncio.gather(steps("a", 2), steps("b", 0), steps("c", 1)) == ["a", "b", "c"]
    assert taken() == ["a0", "b.", "c0", "a1", "c.", "a."]
    none: list[asyncio.Task[int]] = []
    assert await asyncio.gather(*none) == []
    n, s, f = await asyncio.gather(asyncio.sleep(0, 1), steps("s", 0), asyncio.sleep(0, 2.5))
    assert n + 1 == 2 and s == "s" and f == 2.5
    t = asyncio.create_task(steps("t", 1))
    assert await asyncio.gather(t, t, steps("u", 0)) == ["t", "t", "u"]
    taken()
    g = asyncio.gather(steps("x", 3), fail("y"), steps("z", 1))
    try:
        await g
        assert False
    except ValueError as e:
        assert str(e) == "y" and g.done()
    assert taken() == ["x0", "y0", "z0", "x1", "y.", "z.", "x2", "x."]  # the others go on
    rs = await asyncio.gather(steps("i", 0), fail("j"), asyncio.sleep(0), return_exceptions=True)
    assert rs[0] == "i" and isinstance(rs[1], ValueError) and rs[2] is None
    some = [fail(str(i)) if i % 2 else steps(str(i), 0) for i in range(4)]
    assert [str(r) for r in await asyncio.gather(*some, return_exceptions=True)] == ["0", "1", "2", "3"]
    inner = await asyncio.gather(asyncio.gather(steps("1", 1), steps("2", 1)), steps("3", 1))
    assert inner[0] == ["1", "2"] and inner[1] == "3"
    taken()


async def waits() -> None:
    a = asyncio.create_task(steps("a", 1))
    b = asyncio.create_task(steps("b", 4))
    done, pending = await asyncio.wait([a, b], return_when=FIRST_COMPLETED)
    assert done == {a} and pending == {b}
    done, pending = await asyncio.wait({a, b})
    assert done == {a, b} and len(pending) == 0
    c = asyncio.create_task(fail("c", 1))
    d = asyncio.create_task(steps("d", 5))
    done, pending = await asyncio.wait([c, d], return_when=FIRST_EXCEPTION)
    assert done == {c} and isinstance(c.exception(), ValueError) and not d.done()
    slow = asyncio.create_task(asyncio.sleep(30, "slow"))
    some, left = await asyncio.wait([slow], timeout=0.01)
    assert len(some) == 0 and left == {slow}
    slow.cancel()
    await d
    try:
        await asyncio.wait(set[asyncio.Task[int]]())
        assert False
    except ValueError as e:
        assert str(e) == "Set of Tasks/Futures is empty."
    taken()


async def completions() -> None:
    got: list[str] = []
    for c in asyncio.as_completed([steps("a", 3), steps("b", 1), steps("c", 2)]):
        got.append(await c)
    assert got == ["b", "c", "a"]
    got.clear()
    async for f in asyncio.as_completed([steps("a", 2), steps("b", 1)]):
        got.append(f.result())
    assert got == ["b", "a"]
    got.clear()
    try:
        for c in asyncio.as_completed([steps("q", 0), asyncio.sleep(30, "never")], timeout=0.01):
            got.append(await c)
        assert False
    except TimeoutError:
        assert got == ["q"]
    taken()


async def shields() -> None:
    inner = asyncio.create_task(steps("i", 3))
    outer = asyncio.shield(inner)
    await asyncio.sleep(0)
    outer.cancel()
    try:
        await outer
        assert False
    except asyncio.CancelledError:
        pass
    assert not inner.done() and await inner == "i"
    assert await asyncio.shield(steps("j", 1)) == "j"
    try:
        await asyncio.shield(fail("k"))
        assert False
    except ValueError as e:
        assert str(e) == "k"
    taken()


def second(g: asyncio.Future[int]) -> None:
    log.append("second")


async def futures() -> None:
    loop = asyncio.get_running_loop()
    f: asyncio.Future[int] = loop.create_future()
    assert not f.done() and asyncio.isfuture(f) and not asyncio.isfuture(3)
    f.add_done_callback(lambda g: log.append(f"first {g.result()}"))

    f.add_done_callback(second)
    f.add_done_callback(second)
    f.add_done_callback(lambda g: log.append("third"))
    assert f.remove_done_callback(second) == 2
    try:
        f.result()
        assert False
    except asyncio.InvalidStateError as e:
        assert str(e) == "Result is not set."
    loop.call_soon(lambda: f.set_result(5))
    assert await f == 5 and await f == 5
    assert taken() == ["first 5", "third"]
    f.add_done_callback(second)
    assert taken() == []
    await asyncio.sleep(0)
    assert taken() == ["second"]
    try:
        f.set_result(6)
        assert False
    except asyncio.InvalidStateError as e:
        assert str(e) == "invalid state"
    g: asyncio.Future[int] = asyncio.Future()
    g.set_exception(KeyError("k"))
    try:
        await g
        assert False
    except KeyError:
        pass
    h: asyncio.Future[int] = loop.create_future()
    assert h.cancel() and not h.cancel() and h.cancelled() and h.done()
    try:
        h.result()
        assert False
    except asyncio.CancelledError:
        pass


async def callbacks() -> None:
    loop = asyncio.get_running_loop()
    loop.call_soon(lambda: log.append("soon 1"))
    dropped = loop.call_soon(lambda: log.append("dropped"))
    loop.call_soon(lambda: log.append("soon 2"))
    dropped.cancel()
    assert dropped.cancelled()
    await asyncio.sleep(0)
    assert taken() == ["soon 1", "soon 2"]
    now = loop.time()
    loop.call_at(now + 0.03, lambda: log.append("3"))
    loop.call_later(0.01, lambda: log.append("1"))
    gone = loop.call_later(0.015, lambda: log.append("gone"))
    t = loop.call_later(0.02, lambda: log.append("2"))
    assert t.when() >= now + 0.02
    gone.cancel()
    await asyncio.sleep(0.05)
    assert taken() == ["1", "2", "3"] and loop.time() >= now + 0.05
    many = [loop.call_later(20 + i, lambda: log.append("never")) for i in range(120)]
    for m in many:
        m.cancel()
    await asyncio.sleep(0.001)
    results = await asyncio.gather(*[asyncio.sleep(0.001 * (5 - i), i) for i in range(5)])
    assert results == [0, 1, 2, 3, 4] and taken() == []


async def names() -> None:
    t = asyncio.create_task(steps("n", 1), name="the task")
    assert t.get_name() == "the task"
    t.set_name("renamed")
    assert t.get_name() == "renamed"
    me = asyncio.current_task()
    assert me is not None and asyncio.all_tasks() == {me, t}
    assert t.get_loop() is asyncio.get_running_loop()
    await t
    assert asyncio.all_tasks() == {me}

    async def inner() -> bool:
        return asyncio.current_task() is me

    assert await inner() and not await asyncio.create_task(inner())
    taken()


async def everything() -> None:
    await names()
    await order()
    await gathers()
    await waits()
    await completions()
    await shields()
    await futures()
    await callbacks()


def test_tasks() -> None:
    asyncio.run(everything())


def test_loop_by_hand() -> None:
    loop = asyncio.new_event_loop()
    assert loop.run_until_complete(steps("a", 1)) == "a" and not loop.is_running()
    t = loop.create_task(steps("b", 2))
    loop.call_soon(loop.stop)
    loop.run_forever()
    assert not t.done()
    while not t.done():  # as a host that has a loop of its own would
        loop.call_soon(loop.stop)
        loop.run_forever()
    assert t.result() == "b"
    f: asyncio.Future[str] = loop.create_future()
    loop.call_later(0.001, lambda: f.set_result("timer"))
    assert loop.run_until_complete(f) == "timer"
    loop.close()
    assert loop.is_closed()
    try:
        loop.call_soon(lambda: None)
        assert False
    except RuntimeError as e:
        assert str(e) == "Event loop is closed"
    taken()
    with asyncio.Runner() as runner:
        assert runner.run(steps("r", 1)) == "r" and runner.run(steps("s", 0)) == "s"
        assert runner.get_loop().is_running() is False
    try:
        asyncio.get_running_loop()
        assert False
    except RuntimeError as e:
        assert str(e) == "no running event loop"


async def nested_run() -> str:
    c = steps("never", 1)
    try:
        asyncio.run(c)
    except RuntimeError as e:
        c.close()
        return str(e)
    return ""


def test_nested_run() -> None:
    assert asyncio.run(nested_run()) == "asyncio.run() cannot be called from a running event loop"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tasks, test_tasks.__name__)
    registry.add_test_method(test_loop_by_hand, test_loop_by_hand.__name__)
    registry.add_test_method(test_nested_run, test_nested_run.__name__)
