# natpy-test: kind=case expect=run
# summary: work on other threads -- `to_thread`, `run_in_executor`, `call_soon_threadsafe`, a loop on a thread of its own,
#   futures completed and tasks dropped from elsewhere
# exercises: 03-semantics/async.md §13, 03-semantics/concurrency.md
from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from test_registry import ITestRegistry


def blocking(n: int) -> int:
    time.sleep(0.01)
    return n * n


def failing() -> int:
    raise ValueError("in the thread")


async def let_go(gate: threading.Event) -> str:
    await asyncio.sleep(0.001)
    gate.set()
    return "let go"


async def threads() -> None:
    gate = threading.Event()
    t = asyncio.create_task(let_go(gate))
    assert await asyncio.to_thread(lambda: gate.wait(30))  # the loop goes on meanwhile
    assert await t == "let go"
    assert await asyncio.to_thread(lambda: blocking(3)) == 9
    assert await asyncio.gather(*[asyncio.to_thread(squares(i)) for i in range(20)]) == [i * i for i in range(20)]
    try:
        await asyncio.to_thread(failing)
        assert False
    except ValueError as e:
        assert str(e) == "in the thread"
    here = threading.get_ident()
    assert await asyncio.to_thread(threading.get_ident) != here and threading.get_ident() == here
    assert await asyncio.to_thread(lambda: None) is None
    loop = asyncio.get_running_loop()
    with ThreadPoolExecutor(max_workers=2) as pool:
        fs = [loop.run_in_executor(pool, squares(i)) for i in range(5)]
        assert await asyncio.gather(*fs) == [0, 1, 4, 9, 16]
    late = threading.Event()
    try:
        async with asyncio.timeout(0.001):
            await asyncio.to_thread(lambda: late.wait(30))
        assert False
    except TimeoutError:
        late.set()


def squares(i: int) -> Callable[[], int]:
    return lambda: blocking(i)


async def posts() -> None:
    loop = asyncio.get_running_loop()
    done: asyncio.Future[str] = loop.create_future()
    got: list[int] = []

    def work() -> None:
        for i in range(100):
            loop.call_soon_threadsafe(adder(got, i))
        time.sleep(0.005)
        loop.call_soon_threadsafe(lambda: done.set_result("set from a thread"))

    th = threading.Thread(target=work)
    th.start()
    assert await done == "set from a thread" and got == list(range(100))
    th.join()


def adder(to: list[int], i: int) -> Callable[[], None]:
    return lambda: to.append(i)


async def count_to(n: int) -> int:
    total = 0
    for i in range(n):
        await asyncio.sleep(0)
        total += i
    return total


def test_threads() -> None:
    asyncio.run(threads())
    asyncio.run(posts())


def test_loops_on_threads() -> None:
    results: list[int] = [0] * 4

    def own_loop(i: int) -> Callable[[], None]:
        def run() -> None:
            results[i] = asyncio.run(count_to(200 + i))

        return run

    ts = [threading.Thread(target=own_loop(i)) for i in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert results == [sum(range(200 + i)) for i in range(4)]


def test_loop_stopped_from_outside() -> None:
    loop = asyncio.new_event_loop()
    th = threading.Thread(target=loop.run_forever)
    th.start()
    ran = threading.Event()
    loop.call_soon_threadsafe(ran.set)
    assert ran.wait(10)
    loop.call_soon_threadsafe(loop.stop)
    th.join()
    assert not loop.is_running()
    loop.close()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_threads, test_threads.__name__)
    registry.add_test_method(test_loops_on_threads, test_loops_on_threads.__name__)
    registry.add_test_method(test_loop_stopped_from_outside, test_loop_stopped_from_outside.__name__)
