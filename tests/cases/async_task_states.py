# natpy-test: kind=case expect=run
# summary: futures, tasks and loops in the states that are easy to miss -- cancelled as they end, asked what they do not have
#   yet, left behind by a loop that closes or that a SystemExit ends -- and the forms of `gather`, `wait`, `shield` and
#   `as_completed` with what is done, cancelled, repeated or of another loop
# exercises: 03-semantics/async.md §9, §10, §11
from __future__ import annotations

import asyncio
import time
from asyncio import FIRST_COMPLETED, FIRST_EXCEPTION
from collections.abc import Awaitable, Callable, Coroutine, Generator
from typing import Any

from test_registry import ITestRegistry

log: list[str] = []


def taken() -> list[str]:
    out = log[:]
    log.clear()
    return out


async def turns(n: int) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


async def give(n: int, after: int = 0) -> int:
    await turns(after)
    return n


async def fail(text: str, after: int = 0) -> int:
    await turns(after)
    raise ValueError(text)


async def outcome(f: Awaitable[int]) -> str:
    try:
        return str(await f)
    except asyncio.CancelledError as e:
        return f"cancelled {e}".strip()
    except Exception as e:
        return f"{type(e).__name__} {e}"


def note(f: asyncio.Future[int]) -> None:
    log.append("callback")


def ignore(f: asyncio.Future[int]) -> None:
    pass


def leave() -> None:
    raise SystemExit(4)


class Own:
    """An awaitable of its own."""

    def __await__(self) -> Generator[Any, None, int]:
        yield from asyncio.sleep(0).__await__()
        return 11


class Shape:
    def sides(self) -> int:
        return 0


class Square(Shape):
    def sides(self) -> int:
        return 4


async def square() -> Square:
    await asyncio.sleep(0)
    return Square()


async def futures() -> None:
    loop = asyncio.get_running_loop()
    f: asyncio.Future[int] = loop.create_future()
    assert f.remove_done_callback(ignore) == 0
    try:
        f.exception()
        assert False
    except asyncio.InvalidStateError as e:
        assert str(e) == "Exception is not set."
    waiting = asyncio.create_task(outcome(f))
    await turns(1)
    f.add_done_callback(note)
    assert f.remove_done_callback(ignore) == 0  # the task that waits stays
    f.set_exception(ValueError("set"))
    try:
        f.set_exception(ValueError("twice"))
        assert False
    except asyncio.InvalidStateError as e:
        assert str(e) == "invalid state"
    assert await waiting == "ValueError set" and taken() == ["callback"]
    # The first that waits goes away, and another comes after it.
    g: asyncio.Future[int] = loop.create_future()
    done, pending = await asyncio.wait([g], timeout=0)
    assert len(done) == 0 and pending == {g}
    first = asyncio.create_task(asyncio.wait([g]))
    second = asyncio.create_task(outcome(g))
    await turns(1)
    first.cancel()
    await turns(2)
    assert first.cancelled()
    third = asyncio.create_task(outcome(g))
    await turns(1)
    g.set_result(3)
    assert await second == "3" and await third == "3"


async def cancels_itself(how: int, gathering: list[asyncio.Future[list[int]]]) -> int:
    me = asyncio.current_task()
    assert me is not None
    me.cancel()
    if how == 1:
        never: asyncio.Future[int] = asyncio.get_running_loop().create_future()
        await never
    elif how == 2:
        await gathering[0]
    return 1


async def tasks() -> None:
    nothing: list[asyncio.Future[list[int]]] = []
    for how in range(2):
        t = asyncio.create_task(cancels_itself(how, nothing))
        assert await outcome(t) == "cancelled" and t.cancelled()
    t = asyncio.create_task(give(1))
    assert refused(lambda: t.set_result(2)) == "Task does not support set_result operation"
    assert refused(lambda: t.set_exception(ValueError("x"))) == "Task does not support set_exception operation"
    assert t.uncancel() == 0
    assert await t == 1
    slow = asyncio.create_task(give(2, 3))
    await turns(1)
    assert slow.cancel() and slow.cancel() and slow.cancelling() == 2
    assert slow.uncancel() == 1 and slow.uncancel() == 0 and slow.uncancel() == 0
    shape: Coroutine[Any, Any, Shape] = square()
    assert (await asyncio.create_task(shape)).sides() == 4
    assert await asyncio.ensure_future(Own()) == 11
    try:
        await asyncio.sleep(float("nan"))
        assert False
    except ValueError as e:
        assert str(e) == "Invalid delay: NaN (not a number)"
    assert await asyncio.wait_for(done_future(7), 0) == 7


def done_future(n: int) -> asyncio.Future[int]:
    f: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    f.set_result(n)
    return f


def failed_future(text: str) -> asyncio.Future[int]:
    f: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    f.set_exception(ValueError(text))
    return f


async def gathers() -> None:
    once = give(1)
    assert await asyncio.gather(give(0), once, once) == [0, 1, 1]
    spent = give(5)
    await spent
    try:
        await asyncio.gather(give(0), spent)
        assert False
    except RuntimeError as e:
        assert str(e) == "cannot reuse already awaited coroutine"
    g = asyncio.gather(give(1))
    assert await g == [1] and not g.cancel()
    # One child is done when the gathering is cancelled.
    part = asyncio.gather(give(1), give(2, 9))
    await turns(2)
    assert part.cancel() and await outcome_of_list(part) == "cancelled"
    kept = asyncio.gather(give(1, 9), give(2, 9), return_exceptions=True)
    await turns(2)
    assert kept.cancel()
    try:
        await kept
        assert False
    except asyncio.CancelledError:
        pass
    gone = asyncio.create_task(give(1, 9))
    gone.cancel()
    rs = await asyncio.gather(gone, give(2), return_exceptions=True)
    assert isinstance(rs[0], asyncio.CancelledError) and rs[1] == 2
    # Every child is done, and the gathering does not know yet: there is nothing to cancel.
    child = asyncio.create_task(give(3))
    gathering = asyncio.gather(child)
    t = asyncio.create_task(cancels_itself(2, [gathering]))
    assert await outcome(t) == "cancelled" and await gathering == [3]
    a, b, c, d = await asyncio.gather(give(1), word("b"), give(3), word("d"))
    assert (a, b, c, d) == (1, "b", 3, "d")
    r5 = await asyncio.gather(give(1), word("b"), give(3), word("d"), give(5))
    assert r5[4] + 1 == 6 and r5[3] == "d"
    r6 = await asyncio.gather(give(1), word("b"), give(3), word("d"), give(5), word("f"))
    assert r6[5] + "!" == "f!" and len(r6) == 6
    r7 = await asyncio.gather(give(1), word("b"), give(3), word("d"), give(5), word("f"), give(7))
    assert r7[6] + 1 == 8 and len(r7) == 7
    r8 = await asyncio.gather(give(1), word("b"), give(3), word("d"), give(5), word("f"), give(7), word("h"))
    assert r8[7] + "!" == "h!" and len(r8) == 8


async def outcome_of_list(f: Awaitable[list[int]]) -> str:
    try:
        return str(await f)
    except asyncio.CancelledError:
        return "cancelled"


async def word(s: str) -> str:
    await asyncio.sleep(0)
    return s


async def waits() -> None:
    f = done_future(1)
    never = asyncio.create_task(give(0, 50))
    assert await asyncio.wait([f, never], return_when=FIRST_COMPLETED) == ({f}, {never})
    bad = failed_future("early")
    assert await asyncio.wait([bad, never], return_when=FIRST_EXCEPTION) == ({bad}, {never})
    assert isinstance(bad.exception(), ValueError)
    good = asyncio.create_task(give(1))
    late = asyncio.create_task(fail("late", 2))
    gone = asyncio.create_task(give(2, 9))
    gone.cancel()
    done, pending = await asyncio.wait([f, good, late, gone, never], return_when=FIRST_EXCEPTION)
    assert done == {f, good, late, gone} and pending == {never} and str(late.exception()) == "late"
    # Others wait for it too, before and after.
    open_: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    both = [asyncio.create_task(outcome(open_)) for _ in range(2)]
    await turns(1)
    done, pending = await asyncio.wait([open_], timeout=0.001)
    assert len(done) == 0 and pending == {open_}
    open_.cancel()
    assert [await b for b in both] == ["cancelled", "cancelled"]
    never.cancel()
    try:
        await asyncio.wait([f], return_when="SOMETIME")
        assert False
    except ValueError as e:
        assert str(e) == "Invalid return_when value: SOMETIME"
    # Shields.
    assert await asyncio.shield(done_future(4)) == 4
    inner = asyncio.create_task(give(1, 9))
    outer = asyncio.shield(inner)
    await turns(1)
    inner.cancel()
    assert await outcome(outer) == "cancelled"
    # Completions.
    got: list[int] = []
    for each in asyncio.as_completed([give(1, 2), give(2)], timeout=30):
        got.append(await each)
    none: list[Coroutine[Any, Any, int]] = []
    for each in asyncio.as_completed(none, timeout=30):
        got.append(await each)
    it = iter(asyncio.as_completed([give(3)]))
    got.append(await next(it))
    assert got == [2, 1, 3]


async def cancelled_as_it_ends() -> None:
    """What was waited for ends in the turn in which the one who waits is cancelled."""
    loop = asyncio.get_running_loop()
    # A sleep that is cancelled when its time has come too.
    sleeping = asyncio.create_task(asyncio.sleep(0.004))
    await turns(1)
    loop.call_later(0.001, lambda: log.append(str(sleeping.cancel())))
    time.sleep(0.03)
    try:
        await sleeping
        assert False
    except asyncio.CancelledError:
        pass
    assert taken() == ["True"]
    # A timer that was cancelled, behind one that was not, when both are due.
    loop.call_later(0.001, lambda: log.append("due"))
    behind = loop.call_later(0.002, lambda: log.append("cancelled"))
    behind.cancel()
    behind.cancel()
    time.sleep(0.03)
    await turns(2)
    assert taken() == ["due"]
    # Many cancelled ones among more that are not.
    handles = [loop.call_later(1000 + i, lambda: None) for i in range(200)]
    for h in handles[:60]:
        h.cancel()
    await turns(1)
    for h in handles[60:]:
        h.cancel()
    await turns(1)
    # `wait_for` is cancelled as what it cancelled ends.
    stubborn = asyncio.create_task(give_up_late())
    await turns(1)
    waiting = asyncio.create_task(wait_for_it(stubborn))
    await turns(4)
    waiting.cancel()
    assert await outcome(waiting) == "cancelled" and stubborn.done()


async def give_up_late() -> int:
    try:
        await asyncio.sleep(1000)
    except asyncio.CancelledError:
        await turns(2)
        raise
    return 0


async def wait_for_it(t: asyncio.Task[int]) -> int:
    return await asyncio.wait_for(t, 0)


async def failures_nobody_saw() -> None:
    """The loop keeps what failed until somebody looks."""
    loop = asyncio.get_running_loop()
    unseen: asyncio.Future[int] = loop.create_future()
    unseen.set_exception(ValueError("seen late"))
    for i in range(70):
        f: asyncio.Future[int] = loop.create_future()
        f.set_exception(ValueError(str(i)))
        assert str(f.exception()) == str(i)
    assert str(unseen.exception()) == "seen late"


async def everything() -> None:
    await futures()
    await tasks()
    await gathers()
    await waits()
    await cancelled_as_it_ends()
    await failures_nobody_saw()


def test_states() -> None:
    asyncio.run(everything())


def refused(call: Callable[[], object | None]) -> str:
    try:
        call()
    except (RuntimeError, ValueError) as e:
        return str(e)
    return "accepted"


def test_loop_left_early() -> None:
    log.clear()
    loop = asyncio.new_event_loop()
    other = asyncio.new_event_loop()
    f: asyncio.Future[int] = other.create_future()
    assert refused(lambda: loop.run_until_complete(f)) == (
        "The future belongs to a different loop than the one specified as the loop argument")
    other.close()
    c = give(1, 5)
    loop.call_soon(loop.stop)
    assert refused(lambda: loop.run_until_complete(c)) == "Event loop stopped before Future completed."
    # A SystemExit ends the loop at once; what was ready stays ready.
    done: asyncio.Future[int] = loop.create_future()
    done.add_done_callback(lambda g: leave())
    done.add_done_callback(lambda g: log.append("after the callback"))
    for start in (lambda: loop.call_soon(leave), lambda: loop.call_soon(lambda: done.set_result(1))):
        start()
        loop.call_soon(lambda: log.append("after"))
        try:
            loop.run_forever()
            assert False
        except SystemExit as e:
            assert e.code == 4 and not loop.is_running()
    loop.call_soon(loop.stop)
    loop.run_forever()
    assert taken() == ["after", "after", "after the callback"]
    loop.create_task(give(1, 1000))
    loop.run_until_complete(loop.run_in_executor(None, lambda: 3))
    loop.close()
    assert refused(lambda: loop.call_soon_threadsafe(lambda: None)) == "Event loop is closed"


async def loop_in_a_loop() -> str:
    other = asyncio.new_event_loop()
    f: asyncio.Future[int] = other.create_future()
    said = refused(lambda: other.run_until_complete(f))
    other.close()
    runner = asyncio.Runner()
    c = give(1)
    said += "; " + refused(lambda: runner.run(c))
    c.close()
    return said


async def stubborn(how: str) -> None:
    try:
        await asyncio.sleep(1000)
    except asyncio.CancelledError:
        log.append(how)
        if how == "fails":
            raise ValueError("at the end")
        if how == "leaves":
            raise SystemExit(7)


async def leaves_stubborn_tasks() -> None:
    asyncio.create_task(stubborn("fails"))
    asyncio.create_task(stubborn("goes on"))
    asyncio.create_task(stubborn2())
    await asyncio.sleep(0)


async def leaves_one(how: str) -> None:
    asyncio.create_task(stubborn(how))
    await asyncio.sleep(0)


async def stubborn2() -> None:
    await asyncio.sleep(1000)


def test_runners() -> None:
    assert asyncio.run(loop_in_a_loop()) == (
        "Cannot run the event loop while another loop is running; Runner.run() cannot be called from a running event loop")
    asyncio.run(leaves_stubborn_tasks())
    assert sorted(taken()) == ["fails", "goes on"]
    runner = asyncio.Runner()
    runner.close()
    assert runner.run(give(6)) == 6
    runner.close()
    runner.close()
    assert refused(lambda: runner.get_loop()) == "Runner is closed"
    runner = asyncio.Runner()
    runner.run(leaves_one("leaves"))
    try:
        runner.close()
        assert False
    except SystemExit as e:
        assert e.code == 7
    assert taken() == ["leaves"] and refused(lambda: runner.get_loop()) == "Runner is closed"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_states, test_states.__name__)
    registry.add_test_method(test_loop_left_early, test_loop_left_early.__name__)
    registry.add_test_method(test_runners, test_runners.__name__)
