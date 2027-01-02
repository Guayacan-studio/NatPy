# natpy-test: kind=case expect=run
# summary: cancellation -- of a task before it starts, while it waits, in a `finally`, twice, refused and taken back, through
#   `gather` and nested awaits; `except Exception` lets it pass; `timeout`, `wait_for` and `TaskGroup` built on it
# exercises: 03-semantics/async.md §11, §12
from __future__ import annotations

import asyncio

from test_registry import ITestRegistry

log: list[str] = []


def taken() -> list[str]:
    out = log[:]
    log.clear()
    return out


async def forever(name: str) -> None:
    log.append(f"{name} on")
    try:
        await asyncio.sleep(1000)
    except asyncio.CancelledError as e:
        log.append(f"{name} cancelled {e}")
        raise
    finally:
        log.append(f"{name} off")


async def outcome[T](t: asyncio.Task[T]) -> str:
    try:
        await t
    except asyncio.CancelledError as e:
        return f"cancelled{e}"
    except ValueError as e:
        return f"error {e}"
    return "done"


async def basics() -> None:
    t = asyncio.create_task(forever("a"))
    await asyncio.sleep(0)
    assert t.cancel("why") and not t.cancelled() and t.cancelling() == 1
    assert await outcome(t) == "cancelledwhy" and t.cancelled() and not t.cancel()
    assert taken() == ["a on", "a cancelled why", "a off"]
    early = asyncio.create_task(forever("never"))
    early.cancel()
    assert await outcome(early) == "cancelled" and early.cancelled() and taken() == []
    try:
        early.result()
        assert False
    except asyncio.CancelledError:
        pass
    try:
        early.exception()
        assert False
    except asyncio.CancelledError:
        pass


async def swallow() -> str:
    try:
        await asyncio.sleep(1000)
    except asyncio.CancelledError:
        log.append("swallowed")
    await asyncio.sleep(0)
    return "went on"


async def catches_exceptions() -> None:
    while True:
        try:
            await asyncio.sleep(1000)
        except Exception:
            log.append("must not see it")


async def catches_all(bare: bool) -> str:
    try:
        if bare:
            try:
                await asyncio.sleep(1000)
            except:
                return "bare"
        await asyncio.sleep(1000)
    except BaseException as e:
        return type(e).__name__
    return ""


async def turns_into_error() -> None:
    try:
        await asyncio.sleep(1000)
    except (asyncio.CancelledError, KeyError):
        raise ValueError("instead")


async def slow_cleanup() -> None:
    try:
        await asyncio.sleep(1000)
    finally:
        log.append("cleaning")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        log.append("clean")


async def started[T](t: asyncio.Task[T]) -> asyncio.Task[T]:
    await asyncio.sleep(0)
    t.cancel()
    return t


async def handlers() -> None:
    s = await started(asyncio.create_task(swallow()))
    assert await s == "went on" and not s.cancelled() and taken() == ["swallowed"]
    c = await started(asyncio.create_task(catches_exceptions()))
    assert await outcome(c) == "cancelled" and taken() == []
    assert await (await started(asyncio.create_task(catches_all(False)))) == "CancelledError"
    assert await (await started(asyncio.create_task(catches_all(True)))) == "bare"
    assert await outcome(await started(asyncio.create_task(turns_into_error()))) == "error instead"
    k = await started(asyncio.create_task(slow_cleanup()))
    await asyncio.sleep(0)
    assert not k.done() and taken() == ["cleaning"]
    assert await outcome(k) == "cancelled" and taken() == ["clean"]
    k = await started(asyncio.create_task(slow_cleanup()))
    await asyncio.sleep(0)
    k.cancel()  # again, in its `finally`
    assert k.cancelling() == 2
    assert await outcome(k) == "cancelled" and taken() == ["cleaning"]


async def level(n: int) -> None:
    try:
        if n == 0:
            await forever("deep")
        else:
            await level(n - 1)
    finally:
        log.append(str(n))


async def nesting() -> None:
    t = await started(asyncio.create_task(level(2)))
    assert await outcome(t) == "cancelled"
    assert taken() == ["deep on", "deep cancelled ", "deep off", "0", "1", "2"]

    async def both() -> None:
        await asyncio.gather(forever("x"), forever("y"))

    t = asyncio.create_task(both())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    t.cancel()
    assert await outcome(t) == "cancelled"
    assert taken() == ["x on", "y on", "x cancelled ", "x off", "y cancelled ", "y off"]
    # One that waits for another task cancels that one.
    inner = asyncio.create_task(forever("inner"))

    async def waits() -> None:
        await inner

    t = asyncio.create_task(waits())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    t.cancel()
    assert await outcome(t) == "cancelled" and inner.cancelled()
    taken()


async def timeouts() -> None:
    scope = asyncio.timeout(0.01)
    try:
        async with scope:
            await asyncio.sleep(1000)
        assert False
    except TimeoutError:
        assert scope.expired()
    async with asyncio.timeout(1000) as scope:
        await asyncio.sleep(0)
    assert not scope.expired()
    async with asyncio.timeout(None) as scope:
        assert scope.when() is None
        scope.reschedule(asyncio.get_running_loop().time() + 1000)
    try:
        async with asyncio.timeout_at(asyncio.get_running_loop().time() - 1):
            await asyncio.sleep(0)
            await asyncio.sleep(0)
        assert False
    except TimeoutError:
        pass
    try:
        async with asyncio.timeout(1000):
            async with asyncio.timeout(0.01):
                await forever("t")
    except TimeoutError as e:
        assert isinstance(e.__cause__, asyncio.CancelledError)
    assert taken() == ["t on", "t cancelled ", "t off"]
    try:
        async with asyncio.timeout(0.01):
            raise ValueError("own")
    except ValueError as e:
        assert str(e) == "own"
    me = asyncio.current_task()
    assert me is not None and me.cancelling() == 0
    assert await asyncio.wait_for(asyncio.sleep(0, 5), 10) == 5
    assert await asyncio.wait_for(asyncio.sleep(0, 6), None) == 6
    for limit in (0.01, 0.0, -1.0):
        try:
            await asyncio.wait_for(asyncio.sleep(1000), limit)
            assert False
        except TimeoutError:
            pass
    try:
        await asyncio.wait_for(turns_into_error(), 0.01)
    except ValueError as e:
        assert str(e) == "instead"


async def work(name: str, turns: int, error: bool = False) -> str:
    log.append(name)
    try:
        for _ in range(turns):
            await asyncio.sleep(0)
    except asyncio.CancelledError:
        log.append(f"{name} cancelled")
        raise
    if error:
        raise ValueError(name)
    return name


async def groups() -> None:
    async with asyncio.TaskGroup() as tg:
        a = tg.create_task(work("a", 2))
        b = tg.create_task(asyncio.sleep(0, 5), name="b")
        assert b.get_name() == "b"
    assert a.result() == "a" and b.result() == 5
    taken()
    try:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(work("e1", 1, True))
            tg.create_task(work("e2", 1, True))
            tg.create_task(work("long", 50))
        assert False
    except ExceptionGroup as g:
        assert g.message == "unhandled errors in a TaskGroup" and len(g.exceptions) == 2
        assert str(g) == "unhandled errors in a TaskGroup (2 sub-exceptions)"
        assert sorted([str(e) for e in g.exceptions]) == ["e1", "e2"]
    assert taken() == ["e1", "e2", "long", "long cancelled"]
    try:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(work("child", 50))
            await asyncio.sleep(0)
            raise KeyError("body")
    except BaseExceptionGroup as g:
        assert len(g.exceptions) == 1 and isinstance(g.exceptions[0], KeyError)
    assert taken() == ["child", "child cancelled"]
    try:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(work("bad", 1, True))
            await asyncio.sleep(1000)  # cancelled by the failure, which is what is raised
    except ExceptionGroup as g:
        assert str(g.exceptions[0]) == "bad"
    me = asyncio.current_task()
    assert me is not None and me.cancelling() == 0
    taken()

    async def whole() -> None:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(work("w", 50))
            await asyncio.sleep(1000)

    t = await started(asyncio.create_task(whole()))
    assert await outcome(t) == "cancelled"
    print(taken())
    t = asyncio.create_task(whole())
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    t.cancel()
    assert await outcome(t) == "cancelled" and taken() == ["w", "w cancelled"]
    c = work("late", 1)
    try:
        tg.create_task(c)
        assert False
    except RuntimeError:
        pass
    async with asyncio.TaskGroup() as outer:
        async with asyncio.TaskGroup() as inner:
            x = inner.create_task(work("x", 1))
            outer.create_task(work("y", 3))
        assert x.done()
    taken()


async def everything() -> None:
    await basics()
    await handlers()
    await nesting()
    await timeouts()
    await groups()


def test_cancellation() -> None:
    asyncio.run(everything())


async def leaves_tasks() -> str:
    asyncio.create_task(forever("one"))
    asyncio.create_task(forever("two"))
    await asyncio.sleep(0)
    return "left"


def test_run_cancels_the_rest() -> None:
    log.clear()
    assert asyncio.run(leaves_tasks()) == "left"
    assert sorted(taken()) == ["one cancelled ", "one off", "one on", "two cancelled ", "two off", "two on"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_cancellation, test_cancellation.__name__)
    registry.add_test_method(test_run_cancels_the_rest, test_run_cancels_the_rest.__name__)
