# natpy-test: kind=case expect=run
# summary: Lock, Event, Condition, Semaphore, Barrier and the queues: who goes first, and what a cancelled waiter leaves
# exercises: 03-semantics/async.md §12
from __future__ import annotations

import asyncio

from test_registry import ITestRegistry

log: list[str] = []


def taken() -> list[str]:
    out = log[:]
    log.clear()
    return out


async def turns(n: int) -> None:
    for _ in range(n):
        await asyncio.sleep(0)


async def locks() -> None:
    lock = asyncio.Lock()

    async def use(name: str, hold: int = 1) -> None:
        async with lock:
            log.append(f"+{name}")
            await turns(hold)
            log.append(f"-{name}")

    await asyncio.gather(use("a"), use("b"), use("c"))
    assert taken() == ["+a", "-a", "+b", "-b", "+c", "-c"] and not lock.locked()
    a = asyncio.create_task(use("a", 3))
    b = asyncio.create_task(use("b"))
    c = asyncio.create_task(use("c"))
    await turns(2)
    assert lock.locked() and b.cancel()
    await asyncio.wait([a, b, c])
    assert b.cancelled() and taken() == ["+a", "-a", "+c", "-c"]
    # Cancelled as the lock is handed over: the next in line gets it.
    await lock.acquire()
    b = asyncio.create_task(use("b"))
    c = asyncio.create_task(use("c"))
    await turns(1)
    lock.release()
    b.cancel()
    await asyncio.wait([b, c])
    assert taken() == ["+c", "-c"]
    try:
        lock.release()
        assert False
    except RuntimeError as e:
        assert str(e) == "Lock is not acquired."


async def events() -> None:
    event = asyncio.Event()

    async def waiter(name: str) -> None:
        log.append(f"{name} {await event.wait()}")

    ts = [asyncio.create_task(waiter(str(i))) for i in range(3)]
    await turns(1)
    assert not event.is_set() and taken() == []
    ts[1].cancel()
    event.set()
    event.clear()
    await asyncio.wait(ts)
    assert taken() == ["0 True", "2 True"]
    event.set()
    assert event.is_set() and await event.wait()


async def conditions() -> None:
    cond = asyncio.Condition()
    items: list[int] = []

    async def consumer(name: str) -> None:
        async with cond:
            await cond.wait_for(lambda: len(items) > 0)
            log.append(f"{name} {items.pop(0)}")

    ts = [asyncio.create_task(consumer(n)) for n in "abc"]
    await turns(1)
    for i in range(3):
        async with cond:
            items.append(i)
            cond.notify()
        await turns(3)
    await asyncio.gather(*ts)
    assert taken() == ["a 0", "b 1", "c 2"]

    async def plain(name: str) -> None:
        async with cond:
            try:
                await cond.wait()
                log.append(name)
            finally:
                log.append(f"{name} {cond.locked()}")

    ts = [asyncio.create_task(plain(n)) for n in "xyz"]
    await turns(1)
    ts[0].cancel()
    await turns(3)
    async with cond:
        cond.notify_all()
    await asyncio.wait(ts)
    assert taken() == ["x True", "y", "y True", "z", "z True"]
    for what in (lambda: cond.notify(), lambda: cond.release()):
        try:
            what()
            assert False
        except RuntimeError:
            pass
    try:
        await cond.wait()
        assert False
    except RuntimeError as e:
        assert str(e) == "cannot wait on un-acquired lock"
    shared = asyncio.Lock()
    other = asyncio.Condition(shared)
    async with shared:
        assert other.locked()


async def semaphores() -> None:
    sem = asyncio.Semaphore(2)
    most = [0]

    async def limited(i: int) -> int:
        async with sem:
            log.append(str(i))
            most[0] = max(most[0], 2 - free(sem))
            await turns(i % 3)
            return i

    assert await asyncio.gather(*[limited(i) for i in range(6)]) == [0, 1, 2, 3, 4, 5]
    print(taken())
    assert not sem.locked()
    none = asyncio.Semaphore(0)
    w = asyncio.create_task(none.acquire())
    v = asyncio.create_task(none.acquire())
    await turns(1)
    assert none.locked()
    w.cancel()
    none.release()
    assert await v and none.locked()
    bounded = asyncio.BoundedSemaphore(1)
    async with bounded:
        assert bounded.locked()
    try:
        bounded.release()
        assert False
    except ValueError as e:
        assert str(e) == "BoundedSemaphore released too many times"
    try:
        asyncio.Semaphore(-1)
        assert False
    except ValueError:
        pass


def free(sem: asyncio.Semaphore) -> int:
    return 0 if sem.locked() else 1


async def barriers() -> None:
    barrier = asyncio.Barrier(3)

    async def party(name: str) -> int:
        log.append(name)
        n = await barrier.wait()
        log.append(name + "!")
        return n

    assert sorted(await asyncio.gather(party("a"), party("b"), party("c"))) == [0, 1, 2]
    print(taken())
    assert barrier.parties == 3 and barrier.n_waiting == 0 and not barrier.broken
    t = asyncio.create_task(party("d"))
    await turns(2)
    assert barrier.n_waiting == 1
    await barrier.reset()
    try:
        await t
        assert False
    except asyncio.BrokenBarrierError:
        pass
    await barrier.abort()
    assert barrier.broken
    try:
        await barrier.wait()
        assert False
    except asyncio.BrokenBarrierError:
        pass
    taken()


async def queues() -> None:
    q: asyncio.Queue[int] = asyncio.Queue(maxsize=2)

    async def producer(n: int) -> None:
        for i in range(n):
            await q.put(i)
            log.append(f"+{i}")

    async def consumer(n: int) -> None:
        for _ in range(n):
            i = await q.get()
            log.append(f"-{i}")
            q.task_done()

    await asyncio.gather(producer(5), consumer(5))
    print(taken())
    await q.join()
    assert q.empty() and q.maxsize == 2 and q.qsize() == 0
    try:
        q.get_nowait()
        assert False
    except asyncio.QueueEmpty:
        pass
    q.put_nowait(1)
    q.put_nowait(2)
    assert q.full()
    try:
        q.put_nowait(3)
        assert False
    except asyncio.QueueFull:
        pass
    p = asyncio.create_task(q.put(3))
    r = asyncio.create_task(q.put(4))
    await turns(1)
    p.cancel()
    assert await q.get() == 1 and await q.get() == 2
    await r
    assert await q.get() == 4
    for _ in range(3):
        q.task_done()
    try:
        q.task_done()
        q.task_done()
        assert False
    except ValueError as e:
        assert str(e) == "task_done() called too many times"
    g1 = asyncio.create_task(q.get())
    g2 = asyncio.create_task(q.get())
    await turns(1)
    q.put_nowait(7)
    g1.cancel()
    assert await g2 == 7
    last: asyncio.LifoQueue[str] = asyncio.LifoQueue()
    for s in ("a", "b", "c"):
        last.put_nowait(s)
    assert [await last.get() for _ in range(3)] == ["c", "b", "a"]
    first: asyncio.PriorityQueue[tuple[int, str]] = asyncio.PriorityQueue()
    for n, s in ((3, "c"), (1, "z"), (2, "b"), (1, "a"), (5, "e"), (4, "d")):
        await first.put((n, s))
    assert [(await first.get())[1] for _ in range(6)] == ["a", "z", "b", "c", "d", "e"]


async def shutdowns() -> None:
    q: asyncio.Queue[int] = asyncio.Queue()
    waiting = asyncio.create_task(q.get())
    await turns(1)
    q.shutdown()
    try:
        await waiting
        assert False
    except asyncio.QueueShutDown:
        pass
    q = asyncio.Queue()
    q.put_nowait(1)
    q.shutdown()
    assert await q.get() == 1
    for immediate in (False, True):
        q = asyncio.Queue()
        q.put_nowait(1)
        q.shutdown(immediate)
        assert q.qsize() == (0 if immediate else 1)
        try:
            await q.put(2)
            assert False
        except asyncio.QueueShutDown:
            pass


async def everything() -> None:
    await locks()
    await events()
    await conditions()
    await semaphores()
    await barriers()
    await queues()
    await shutdowns()


def test_primitives() -> None:
    asyncio.run(everything())


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_primitives, test_primitives.__name__)
