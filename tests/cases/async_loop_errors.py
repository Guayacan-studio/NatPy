# natpy-test: kind=case expect=run
# summary: what the loop does with errors -- of callbacks, of tasks nobody awaits, its exception handler -- and the misuse it
#   refuses: a loop inside a loop, a closed or running one, an awaitable of another loop, no loop at all
# exercises: 03-semantics/async.md §9, §12
from __future__ import annotations

import asyncio

from test_registry import ITestRegistry

log: list[str] = []


def message(f: asyncio.Future[int]) -> str:
    e = f.exception()
    return "" if e is None else str(e)


async def fail(text: str) -> int:
    await asyncio.sleep(0)
    raise ValueError(text)


async def one() -> int:
    return 1


def broken() -> None:
    raise KeyError("callback")


async def refusals() -> None:
    loop = asyncio.get_running_loop()
    assert asyncio.get_event_loop() is loop and loop.is_running()
    c = one()
    for attempt in range(3):
        try:
            if attempt == 0:
                loop.run_until_complete(loop.create_future())
            elif attempt == 1:
                loop.run_forever()
            else:
                loop.close()
            assert False
        except RuntimeError as e:
            log.append(str(e))
    assert await c == 1
    assert log == ["This event loop is already running", "This event loop is already running", "Cannot close a running event loop"]
    log.clear()
    other = asyncio.new_event_loop()
    try:
        other.run_forever()
        assert False
    except RuntimeError as e:
        assert str(e) == "Cannot run the event loop while another loop is running"
    foreign: asyncio.Future[int] = other.create_future()
    try:
        await foreign
        assert False
    except RuntimeError as e:
        assert "attached to a different loop" in str(e)
    other.close()
    own: list[asyncio.Task[None]] = []

    async def waits_for_itself() -> None:
        await own[0]

    own.append(asyncio.create_task(waits_for_itself()))
    try:
        await own[0]
        assert False
    except RuntimeError as e:
        assert "Task cannot await on itself" in str(e)


async def after_errors() -> int:
    """A callback that raises does not stop the others."""
    loop = asyncio.get_running_loop()
    loop.call_soon(broken)
    loop.call_soon(lambda: log.append("next"))
    f: asyncio.Future[int] = loop.create_future()
    f.add_done_callback(lambda g: broken())
    f.add_done_callback(lambda g: log.append("second"))
    f.set_result(1)
    for _ in range(3):
        await asyncio.sleep(0)
    t = asyncio.create_task(fail("seen"))
    await asyncio.wait([t])
    assert message(t) == "seen"
    return await f


def test_refusals() -> None:
    asyncio.run(refusals())
    try:
        asyncio.create_task(one())
        assert False
    except RuntimeError as e:
        assert str(e) == "no running event loop"
    try:
        asyncio.current_task()
        assert False
    except RuntimeError as e:
        assert str(e) == "no running event loop"
    loop = asyncio.new_event_loop()
    loop.close()
    loop.close()
    c = one()
    try:
        loop.run_until_complete(c)
        assert False
    except RuntimeError as e:
        assert str(e) == "Event loop is closed"
    c.close()


def test_errors_of_callbacks() -> None:
    log.clear()
    assert asyncio.run(after_errors()) == 1
    assert log == ["next", "second"]




async def exits() -> int:
    try:
        await asyncio.sleep(0)
        raise SystemExit(3)
    finally:
        log.append("left")


def test_system_exit() -> None:
    log.clear()
    try:
        asyncio.run(exits())
        assert False
    except SystemExit as e:
        assert e.code == 3
    assert log == ["left"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_refusals, test_refusals.__name__)
    registry.add_test_method(test_errors_of_callbacks, test_errors_of_callbacks.__name__)
    registry.add_test_method(test_system_exit, test_system_exit.__name__)
