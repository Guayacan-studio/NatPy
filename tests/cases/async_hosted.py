# natpy-test: kind=native-only expect=run
# summary: a loop that a host's event loop drives (`run_hosted`, which CPython has not): one call of the host at a time, at the
#   next timer, and a new one when something is posted, also where the host refuses; the loop's exception handler, which takes
#   other arguments than CPython's; and what only NatPy's futures answer
# exercises: 03-semantics/async.md §14
from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable


class Host:
    """The event loop of a user interface, as far as `schedule` needs one. Time is counted, not waited for."""

    lock: threading.Lock
    due: list[tuple[float, Callable[[], None]]]
    asked: int

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.due = []
        self.asked = 0

    def schedule(self, delay: float, tick: Callable[[], None]) -> None:
        with self.lock:
            self.asked += 1
            self.due.append((delay, tick))

    def run(self, most: float = 100.0) -> int:
        """Calls what is due within `most` seconds until nothing is."""
        ran = 0
        while True:
            with self.lock:
                ready = [tick for delay, tick in self.due if delay <= most]
                self.due = [(delay, tick) for delay, tick in self.due if delay > most]
            if len(ready) == 0:
                return ran
            for tick in ready:
                tick()
                ran += 1


log: list[str] = []


async def work(name: str, turns: int) -> str:
    for i in range(turns):
        log.append(f"{name}{i}")
        await asyncio.sleep(0)
    return name


async def both(done: asyncio.Event) -> None:
    log.extend(await asyncio.gather(work("a", 2), work("b", 1)))
    await done.wait()
    log.append("done")


class Refuses(Exception):
    pass


def refuse(delay: float, tick: Callable[[], None]) -> None:
    raise Refuses()


def refusing_host() -> None:
    """A host that cannot be asked: who asked hears of it."""
    loop = asyncio.new_event_loop()
    try:
        loop.run_hosted(refuse)
        assert False
    except Refuses:
        pass
    loop.close()
    ticks: list[Callable[[], None]] = []

    def once(delay: float, tick: Callable[[], None]) -> None:
        if len(ticks) > 0:
            raise Refuses()
        ticks.append(tick)

    loop = asyncio.new_event_loop()
    loop.create_task(work("refused", 3))
    loop.run_hosted(once)
    try:
        ticks[0]()  # a turn, after which the host is asked for another
        assert False
    except Refuses:
        pass
    loop.close()


async def posts_to_itself(loop: asyncio.AbstractEventLoop) -> None:
    """What the loop's own thread posts is work for another call of the host."""
    loop.call_soon_threadsafe(lambda: log.append("posted by itself"))
    try:
        loop.run_hosted(refuse)
    except RuntimeError as e:
        log.append(str(e))


def own_posts() -> None:
    log.clear()
    host = Host()
    loop = asyncio.new_event_loop()
    loop.create_task(posts_to_itself(loop))
    loop.run_hosted(host.schedule)
    assert host.run() == 2
    assert log == ["This event loop is already running", "posted by itself"]
    loop.close()


def leaves() -> None:
    raise SystemExit(3)


def exits() -> None:
    """A SystemExit ends the call of the host, which gets it, and not the loop."""
    log.clear()
    host = Host()
    loop = asyncio.new_event_loop()
    loop.call_soon(leaves)
    loop.call_soon(lambda: log.append("next call"))
    loop.run_hosted(host.schedule)
    try:
        host.run()
        assert False
    except SystemExit as e:
        assert e.code == 3 and log == []
    host.run()
    assert log == ["next call"]
    loop.close()


async def handled() -> None:
    loop = asyncio.get_running_loop()
    loop.set_exception_handler(lambda l, message, e: log.append(f"{l is loop} {message}: {e}"))

    def broken() -> None:
        raise ValueError("callback")

    loop.call_soon(broken)
    await asyncio.sleep(0)
    loop.set_exception_handler(None)
    f: asyncio.Future[int] = loop.create_future()
    assert f.cancelling() == 0 and f.uncancel() == 0 and f.get_name() == ""
    f.cancel()


def handlers() -> None:
    log.clear()
    asyncio.run(handled())
    assert log == ["True Exception in callback: callback"]


def __main__() -> int:
    refusing_host()
    own_posts()
    exits()
    handlers()
    log.clear()
    host = Host()
    loop = asyncio.new_event_loop()
    try:
        loop.run_hosted()
        assert False
    except RuntimeError as e:
        assert str(e) == "run_hosted() needs a 'schedule' outside a browser"
    done = asyncio.Event()
    task = loop.create_task(both(done))
    loop.run_hosted(host.schedule)
    assert log == [] and len(host.due) == 1  # nothing runs before the host does
    try:
        loop.run_hosted(host.schedule)
        assert False
    except RuntimeError as e:
        assert str(e) == "This event loop already runs on a host"
    assert host.run() > 2 and log == ["a0", "b0", "a1", "a", "b"]
    assert len(host.due) == 0 and not task.done() and not loop.is_running()  # idle: the host is not asked for anything
    asked = host.asked
    loop.call_soon_threadsafe(done.set)
    loop.call_soon_threadsafe(lambda: log.append("posted"))
    assert host.asked == asked + 1  # once for both
    host.run()
    assert task.done() and log[-2:] == ["posted", "done"]

    timer = loop.create_task(asyncio.sleep(3600.0, 5))  # far enough that no slow machine reaches it
    loop.call_soon_threadsafe(lambda: None)
    host.run(0.0)
    assert not timer.done() and len(host.due) == 1 and 0.0 < host.due[0][0] <= 3600.0

    def post() -> None:
        loop.call_soon_threadsafe(lambda: log.append("from a thread"))

    other = threading.Thread(target=post)
    other.start()
    other.join()
    assert len(host.due) == 2
    host.run(0.0)
    assert log[-1] == "from a thread"
    assert len(host.due) == 2  # the host still holds the call asked for before the thread's
    _, outdated = host.due.pop(0)
    asked = host.asked
    outdated()
    assert host.asked == asked and not timer.done()  # a later one took its place: it does nothing
    timer.cancel()
    timer = loop.create_task(asyncio.sleep(0.02, 5))
    loop.call_soon_threadsafe(lambda: None)
    while not timer.done():
        host.run()
    assert timer.result() == 5

    loop.call_soon_threadsafe(lambda: None)
    loop.close()
    assert host.run() == 1  # a call that comes late finds the loop closed
    return 0
