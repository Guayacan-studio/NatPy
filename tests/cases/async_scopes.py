# natpy-test: kind=case expect=run
# summary: `timeout`, `TaskGroup`, the locks, barriers and queues at their edges -- entered twice or not at all, cancelled as
#   they end, a SystemExit inside them, a turn that was given and not used, a shutdown while tasks wait
# exercises: 03-semantics/async.md §7, §11, §12
from __future__ import annotations

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable

from test_registry import ITestRegistry

log: list[str] = []


def taken() -> list[str]:
    out = log[:]
    log.clear()
    return out


async def turns(n: int) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


async def ended[T](t: Awaitable[T]) -> str:
    try:
        await t
    except asyncio.CancelledError:
        return "cancelled"
    except BaseExceptionGroup as g:
        return f"{g} {[str(e) for e in g.exceptions]}"
    except Exception as e:
        return type(e).__name__ + (f" {e}" if str(e) else "")
    return "done"


async def timeouts() -> None:
    loop = asyncio.get_running_loop()
    scope = asyncio.timeout(1000)
    try:
        scope.reschedule(5)
        assert False
    except RuntimeError as e:
        assert str(e) == "Timeout has not been entered"
    async with scope:
        scope.reschedule(loop.time() + 2000)
        scope.reschedule(None)
    try:
        scope.reschedule(1)
        assert False
    except RuntimeError as e:
        assert str(e) == "Cannot change state of finished Timeout"
    try:
        async with scope:
            assert False
    except RuntimeError as e:
        assert str(e) == "Timeout has already been entered"
    late = asyncio.timeout(0)
    try:
        async with late:
            try:
                await asyncio.sleep(1000)
            finally:
                assert late.expired()
        assert False
    except TimeoutError:
        assert late.expired()

    async def cancelled_too() -> None:
        """Cancelled by others as well: that is what it ends with."""
        me = asyncio.current_task()
        assert me is not None
        async with asyncio.timeout(0.001):
            me.cancel()
            try:
                await asyncio.sleep(1000)
            except asyncio.CancelledError:
                log.append(str(me.cancelling()))
            await asyncio.sleep(1000)

    assert await ended(asyncio.create_task(cancelled_too())) == "cancelled" and taken() == ["1"]


async def work(name: str, n: int) -> str:
    try:
        await turns(n)
    except asyncio.CancelledError:
        log.append(name + " cancelled")
        raise
    log.append(name)
    return name


async def fail(name: str, n: int) -> str:
    await turns(n)
    raise ValueError(name)


async def leave(n: int) -> None:
    await turns(n)
    raise SystemExit(n)


async def groups() -> None:
    tg = asyncio.TaskGroup()
    early = work("early", 0)
    try:
        tg.create_task(early)
        assert False
    except RuntimeError:
        pass
    await tg.__aexit__(None, None, None)
    tg = asyncio.TaskGroup()
    async with tg:
        pass
    try:
        async with tg:
            assert False
    except RuntimeError:
        pass

    async def grows(group: asyncio.TaskGroup) -> None:
        await turns(2)  # the group waits already
        group.create_task(work("grown", 1))

    async with asyncio.TaskGroup() as tg:
        tg.create_task(grows(tg))
    assert taken() == ["grown"]

    async def too_late(group: asyncio.TaskGroup) -> None:
        try:
            await asyncio.sleep(1000)
        finally:
            c = work("never", 0)
            try:
                group.create_task(c)
            except RuntimeError:
                log.append("refused")

    async def one_fails() -> None:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(too_late(tg))
            tg.create_task(fail("f", 2))

    assert await ended(one_fails()) == "unhandled errors in a TaskGroup (1 sub-exception) ['f']"
    assert taken() == ["refused"]

    async def whole(fails: bool) -> None:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(work("w", 9))
            if fails:
                tg.create_task(fails_when_cancelled())

    # Cancelled while it waits for its tasks: that is raised, unless one of them fails on the way.
    for fails in (False, True):
        t = asyncio.create_task(whole(fails))
        await turns(3)
        t.cancel()
        said = await ended(t)
        assert said == ("unhandled errors in a TaskGroup (1 sub-exception) ['on the way']" if fails else "cancelled")
    assert taken() == ["w cancelled", "w cancelled"]

    async def both() -> None:
        """A task fails in the turn in which others cancel the one that waits for the group."""
        async with asyncio.TaskGroup() as tg:
            tg.create_task(fail("same turn", 2))
            await asyncio.sleep(1000)

    t = asyncio.create_task(both())
    await turns(4)
    log.append(str(t.cancel()))
    said = await ended(t)
    assert "same turn" in said and taken() == ["True"]

    # The one task left ends, and the parent is cancelled, before the group hears of it.
    async def cancels(of: list[asyncio.Task[None]]) -> None:
        await turns(2)
        of[0].cancel()

    parents: list[asyncio.Task[None]] = []

    async def last_child() -> None:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(cancels(parents))

    parents.append(asyncio.create_task(last_child()))
    assert await ended(parents[0]) == "cancelled"

    async def last_works() -> None:
        async with asyncio.TaskGroup() as tg:
            tg.create_task(work("last", 3))

    t = asyncio.create_task(last_works())
    await turns(5)
    assert taken() == ["last"]  # in this turn
    t.cancel()
    assert await ended(t) == "cancelled"


async def fails_when_cancelled() -> None:
    try:
        await asyncio.sleep(1000)
    except asyncio.CancelledError:
        raise ValueError("on the way")


async def leaves_from_the_body() -> None:
    async with asyncio.TaskGroup() as tg:
        tg.create_task(work("child", 9))
        await turns(1)
        raise SystemExit(5)


async def leaves_from_tasks() -> None:
    async with asyncio.TaskGroup() as tg:
        tg.create_task(leave(1))
        tg.create_task(leave(1))  # in the same turn


async def outlived() -> None:
    """The group is entered by hand and never left, and its task fails after this one ended."""
    tg = asyncio.TaskGroup()
    await tg.__aenter__()
    tg.create_task(fail("outlives its parent", 2))


async def outlives() -> None:
    await asyncio.create_task(outlived())
    await turns(5)


def test_system_exit_in_groups() -> None:
    log.clear()
    try:
        asyncio.run(leaves_from_the_body())
        assert False
    except SystemExit as e:
        assert e.code == 5
    assert taken() == ["child cancelled"]
    loop = asyncio.new_event_loop()
    t = loop.create_task(leaves_from_tasks())
    codes: list[str] = []
    while not t.done():
        try:
            loop.run_until_complete(t)
        except SystemExit as e:
            codes.append(str(e.code))
    loop.close()
    assert codes == ["1", "1", "1"]  # each task's, and the group's
    asyncio.run(outlives())


async def locks() -> None:
    lock = asyncio.Lock()
    await lock.acquire()

    async def use(name: str) -> None:
        async with lock:
            log.append(name)

    first = asyncio.create_task(use("first"))
    await turns(1)
    lock.release()  # it goes to the one that waits, though nobody has it yet
    assert not lock.locked()
    await use("second")
    await first
    assert taken() == ["first", "second"]
    await lock.acquire()
    gone = asyncio.create_task(use("gone"))
    await turns(1)
    gone.cancel()
    lock.release()
    await lock.acquire()  # the one in line was cancelled
    lock.release()
    await ended(gone)
    event = asyncio.Event()
    event.set()
    event.set()
    assert event.is_set()


async def conditions() -> None:
    cond = asyncio.Condition()

    async def wait() -> None:
        async with cond:
            await cond.wait()

    # Cancelled twice: while it waits, and while it takes the lock again.
    t = asyncio.create_task(wait())
    await turns(1)
    await cond.acquire()
    t.cancel()
    await turns(1)
    t.cancel()
    await turns(1)
    assert not t.done()
    cond.notify(5)
    cond.release()
    assert await ended(t) == "cancelled" and not cond.locked()
    ts = [asyncio.create_task(wait()) for _ in range(2)]
    await turns(1)
    async with cond:
        cond.notify(5)
    assert [await ended(t) for t in ts] == ["done", "done"]


async def semaphores() -> None:
    sem = asyncio.Semaphore(0)
    a = asyncio.create_task(sem.acquire())
    await turns(1)
    sem.release()
    sem.release()
    assert sem.locked()  # one is free, but `a` goes first
    assert await a and not sem.locked()
    await sem.acquire()
    # Let through, and cancelled before it goes: its turn is the next one's.
    b = asyncio.create_task(sem.acquire())
    c = asyncio.create_task(sem.acquire())
    await turns(1)
    sem.release()
    b.cancel()
    assert await ended(b) == "cancelled" and await c
    b = asyncio.create_task(sem.acquire())
    await turns(1)
    sem.release()
    b.cancel()
    assert await ended(b) == "cancelled" and not sem.locked()


async def barriers() -> None:
    try:
        asyncio.Barrier(0)
        assert False
    except ValueError as e:
        assert "parties must be >= 1" in str(e)
    barrier = asyncio.Barrier(2)
    await barrier.reset()

    async def party(name: str) -> None:
        log.append(f"{name}{await barrier.wait()}")

    # A third arrives while the first two leave, and waits for a fourth.
    ts = [asyncio.create_task(party(n)) for n in "abc"]
    await turns(1)
    assert barrier.n_waiting == 0
    await turns(5)
    assert barrier.n_waiting == 1
    await party("d")
    await asyncio.wait(ts)
    assert sorted(taken()) == ["a0", "b1", "c0", "d1"]
    t = asyncio.create_task(party("e"))
    await turns(1)
    await barrier.reset()
    await barrier.reset()
    assert await ended(t) == "BrokenBarrierError Abort or reset of barrier"
    # One arrives before those a reset sends away have left.
    t = asyncio.create_task(party("h"))
    await turns(1)
    fourth = asyncio.create_task(party("i"))
    await barrier.reset()
    await party("j")
    await fourth
    assert await ended(t) == "BrokenBarrierError Abort or reset of barrier" and len(taken()) == 2
    t = asyncio.create_task(party("f"))
    await turns(1)
    await barrier.abort()
    assert await ended(t) == "BrokenBarrierError Abort or reset of barrier" and barrier.broken
    assert await ended(party("g")) == "BrokenBarrierError Barrier aborted" and barrier.n_waiting == 0
    other = asyncio.Barrier(2)
    gone = asyncio.create_task(other.wait())
    await turns(1)
    gone.cancel()
    assert await ended(gone) == "cancelled" and not other.broken and other.n_waiting == 0
    first = asyncio.create_task(other.wait())
    async with other as position:
        assert position == 0 and await first == 1


class Plain:
    """It has no order."""


async def queues() -> None:
    q: asyncio.Queue[int] = asyncio.Queue(1)
    q.put_nowait(1)
    # Woken and cancelled at once: the turn goes to the next.
    a = asyncio.create_task(q.put(2))
    b = asyncio.create_task(q.put(3))
    await turns(1)
    assert q.get_nowait() == 1
    a.cancel()
    assert await ended(a) == "cancelled" and await ended(b) == "done" and q.get_nowait() == 3
    # The same, with the room taken by somebody else meanwhile.
    q.put_nowait(4)
    a = asyncio.create_task(q.put(5))
    await turns(1)
    q.get_nowait()
    q.put_nowait(6)
    a.cancel()
    assert await ended(a) == "cancelled" and q.get_nowait() == 6
    a = asyncio.create_task(q.put(7))
    await a
    b = asyncio.create_task(q.put(8))
    await turns(1)
    b.cancel()
    q.get_nowait()
    assert await ended(b) == "cancelled" and q.empty()
    # Getters alike.
    g1 = asyncio.create_task(q.get())
    g2 = asyncio.create_task(q.get())
    await turns(1)
    g2.cancel()
    q.put_nowait(9)
    assert await g1 == 9 and await ended(g2) == "cancelled"
    g1 = asyncio.create_task(q.get())
    await turns(1)
    g1.cancel()
    await turns(1)
    g1 = asyncio.create_task(q.get())
    await turns(1)
    q.put_nowait(10)
    g1.cancel()
    assert q.get_nowait() == 10 and await ended(g1) == "cancelled"
    g1 = asyncio.create_task(q.get())
    await turns(1)
    g1.cancel()
    q.put_nowait(11)
    assert await ended(g1) == "cancelled" and q.get_nowait() == 11
    waits = asyncio.create_task(q.join())
    await turns(1)
    assert not waits.done()
    for _ in range(8):
        q.task_done()
    await waits
    # Shut down with tasks in line.
    q = asyncio.Queue(1)
    q.put_nowait(1)
    a = asyncio.create_task(q.put(2))
    await turns(1)
    q.shutdown()
    assert await ended(a) == "QueueShutDown" and await q.get() == 1
    try:
        q.get_nowait()
        assert False
    except asyncio.QueueShutDown:
        pass
    assert await ended(q.get()) == "QueueShutDown"
    q = asyncio.Queue()
    q.put_nowait(1)
    q.task_done()
    q.shutdown(True)
    await q.join()
    q = asyncio.Queue()
    q.put_nowait(1)
    q.put_nowait(2)
    q.get_nowait()
    q.shutdown(immediate=True)
    assert q.empty()
    q.task_done()
    await q.join()
    first: asyncio.PriorityQueue[int] = asyncio.PriorityQueue()
    for n in (1, 50, 2, 60, 70, 3, 4, 61, 62, 71, 72, 5):
        first.put_nowait(n)
    assert [first.get_nowait() for _ in range(12)] == [1, 2, 3, 4, 5, 50, 60, 61, 62, 70, 71, 72]
    unordered: asyncio.PriorityQueue[Plain] = asyncio.PriorityQueue()
    unordered.put_nowait(Plain())
    try:
        unordered.put_nowait(Plain())
        assert False
    except TypeError:
        pass


async def guarded(name: str, starts: Callable[[], AsyncGenerator[int, None]] | None = None) -> AsyncGenerator[int, None]:
    try:
        yield 1
        yield 2
    finally:
        if starts is not None:
            g = starts()
            kept.append(g)
            await anext(g)
        log.append(name)


kept: list[AsyncGenerator[int, None]] = []


async def closes(other: AsyncGenerator[int, None]) -> AsyncGenerator[int, None]:
    try:
        yield 1
    finally:
        await other.aclose()
        log.append("closes")


async def deaf() -> AsyncGenerator[int, None]:
    try:
        yield 1
    except:
        log.append("deaf")
    yield 2


async def tells() -> AsyncGenerator[int, None]:
    try:
        yield 1
    except:
        log.append("told")
        raise


async def quits() -> AsyncGenerator[int, None]:
    try:
        yield 1
    finally:
        raise GeneratorExit()


async def breaks() -> AsyncGenerator[int, None]:
    try:
        yield 1
    finally:
        raise ValueError("in the finally")


async def slow() -> AsyncGenerator[int, None]:
    await asyncio.sleep(0)
    yield 1


async def generators() -> None:
    g = guarded("named")
    async for n in g:
        break
    assert taken() == [] and await anext(g) == 2
    await g.aclose()
    assert taken() == ["named"]
    d = deaf()
    assert await anext(d) == 1
    try:
        await d.aclose()
        assert False
    except RuntimeError as e:
        assert str(e) == "async generator ignored GeneratorExit"
    assert taken() == ["deaf"]
    t = tells()
    assert await anext(t) == 1
    await t.aclose()
    assert taken() == ["told"]
    q = quits()
    assert await anext(q) == 1 and await ended(q.aclose()) == "done"
    b = breaks()
    assert await anext(b) == 1
    assert await ended(b.aclose()) == "ValueError in the finally"
    busy = slow()
    pulls = asyncio.create_task(pull(busy))
    await turns(1)
    assert await ended(busy.aclose()) == "RuntimeError aclose(): asynchronous generator is already running"
    assert await pulls == 1


async def pull(g: AsyncGenerator[int, None]) -> int:
    return await anext(g)


async def leaves_open() -> None:
    """At the end of the loop: one closes another, and one starts another."""
    b = guarded("b")
    a = closes(b)
    c = guarded("c", lambda: guarded("started late"))
    kept.extend([a, b, c])
    for g in (a, b, c):
        assert await anext(g) == 1


async def everything() -> None:
    await timeouts()
    await groups()
    await locks()
    await conditions()
    await semaphores()
    await barriers()
    await queues()
    await generators()


def test_scopes() -> None:
    log.clear()
    asyncio.run(everything())


def test_generators_left_open() -> None:
    log.clear()
    asyncio.run(leaves_open())
    assert sorted(taken()) == ["b", "c", "closes"]


async def starts(g: AsyncGenerator[int, None], other: AsyncGenerator[int, None]) -> None:
    assert await anext(g) == 1
    await other.aclose()


def test_generator_of_two_loops() -> None:
    """It begins in one loop and ends in another, which has one of its own."""
    log.clear()
    first = asyncio.new_event_loop()
    second = asyncio.new_event_loop()
    a = guarded("a")
    b = guarded("b")
    first.run_until_complete(pull(a))
    second.run_until_complete(starts(b, a))
    assert taken() == ["a"]
    second.run_until_complete(b.aclose())
    first.close()
    second.close()
    assert taken() == ["b"]


def test_exception_groups() -> None:
    try:
        ExceptionGroup("none", [])
        assert False
    except ValueError as e:
        assert str(e) == "second argument (exceptions) must be a non-empty sequence"
    assert str(ExceptionGroup("one", [ValueError()])) == "one (1 sub-exception)"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_scopes, test_scopes.__name__)
    registry.add_test_method(test_system_exit_in_groups, test_system_exit_in_groups.__name__)
    registry.add_test_method(test_generators_left_open, test_generators_left_open.__name__)
    registry.add_test_method(test_generator_of_two_loops, test_generator_of_two_loops.__name__)
    registry.add_test_method(test_exception_groups, test_exception_groups.__name__)
