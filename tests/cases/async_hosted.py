# natpy-test: kind=native-only expect=run
# summary: a loop that a host's event loop drives (`run_hosted`, which CPython has not): one call of the host at a time, at the
#   next timer, and a new one when something is posted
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


def __main__() -> int:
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

    timer = loop.create_task(asyncio.sleep(0.02, 5))
    loop.call_soon_threadsafe(lambda: None)
    host.run(0.0)
    assert not timer.done() and len(host.due) == 1 and 0.0 < host.due[0][0] <= 0.02

    def post() -> None:
        loop.call_soon_threadsafe(lambda: log.append("from a thread"))

    other = threading.Thread(target=post)
    other.start()
    other.join()
    assert len(host.due) == 2
    host.run(0.0)
    assert log[-1] == "from a thread"
    while not timer.done():
        host.run()
    assert timer.result() == 5

    loop.call_soon_threadsafe(lambda: None)
    loop.close()
    assert host.run() == 1  # a call that comes late finds the loop closed
    return 0
