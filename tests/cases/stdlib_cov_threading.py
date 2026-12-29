# natpy-test: kind=case expect=run
# summary: the timeouts, misuse errors and broken states of locks, conditions, semaphores and barriers, threads that
#   are daemons, have no target or name themselves, and atexit.unregister of what was never registered
# exercises: 03-semantics/concurrency.md, 05-stdlib/scope-triage.md

from __future__ import annotations
import atexit
import threading
import time
from typing import Callable
from test_registry import ITestRegistry


def _error(run: Callable[[], object | None]) -> str:
    try:
        return repr(run())
    except threading.BrokenBarrierError as e:
        return "BrokenBarrierError"
    except RuntimeError as e:
        return "RuntimeError"
    except ValueError as e:
        return "ValueError: " + str(e)


class _Holder(threading.Thread):
    """Holds a lock until told to let go."""

    lock: threading.Lock
    rlock: threading.RLock
    ready: threading.Event
    let_go: threading.Event

    def __init__(self, lock: threading.Lock, rlock: threading.RLock) -> None:
        super().__init__()
        self.lock = lock
        self.rlock = rlock
        self.ready = threading.Event()
        self.let_go = threading.Event()

    def run(self) -> None:
        with self.lock, self.rlock:
            self.ready.set()
            self.let_go.wait()


def test_lock_timeouts() -> None:
    lock: threading.Lock = threading.Lock()
    rlock: threading.RLock = threading.RLock()
    print(lock.acquire(True, 0.5), lock.locked(), lock.acquire(False), lock.acquire(True, 0.01))
    lock.release()
    print(rlock.acquire(True, 0.5), rlock.acquire(False), rlock.acquire())
    for i in range(3):
        rlock.release()
    holder: _Holder = _Holder(lock, rlock)
    holder.start()
    holder.ready.wait()
    print(lock.acquire(False), lock.acquire(timeout=0.01), rlock.acquire(False), rlock.acquire(timeout=0.01))
    print(_error(lambda: rlock.release()))
    holder.let_go.set()
    holder.join()
    print(lock.acquire(timeout=5), rlock.acquire(timeout=5))
    lock.release()
    rlock.release()
    print(_error(lambda: lock.release()), _error(lambda: rlock.release()))


def _misuse(c: threading.Condition, recursive: bool) -> None:
    print(_error(lambda: c.wait()), _error(lambda: c.notify()), _error(lambda: c.notify_all()))
    with c:
        print(c.wait(0.01), c.wait_for(lambda: False, 0.01), c.wait_for(lambda: True, 0.01), c.acquire(False))
        if recursive:
            c.release()


def test_condition_misuse() -> None:
    _misuse(threading.Condition(threading.Lock()), False)
    _misuse(threading.Condition(), True)


def test_semaphore_misuse() -> None:
    s: threading.Semaphore = threading.Semaphore(1)
    print(s.acquire(timeout=0.5), s.acquire(timeout=0.01), s.acquire(False))
    print(_error(lambda: s.acquire(False, 1.0)), _error(lambda: s.release(0)), _error(lambda: threading.Semaphore(-1).acquire(False)))
    s.release(2)
    print(s.acquire(False), s.acquire(False), s.acquire(False))
    b: threading.BoundedSemaphore = threading.BoundedSemaphore(1)
    print(_error(lambda: b.release()), b.acquire(), _error(lambda: b.release()))


class _Waiter(threading.Thread):
    barrier: threading.Barrier
    outcome: str

    def __init__(self, barrier: threading.Barrier) -> None:
        super().__init__()
        self.barrier = barrier
        self.outcome = ""

    def run(self) -> None:
        try:
            self.barrier.wait()
            self.outcome = "passed"
        except threading.BrokenBarrierError:
            self.outcome = "broken"


def _until_waiting(barrier: threading.Barrier, n: int) -> None:
    while barrier.n_waiting < n:
        time.sleep(0.001)


def _explode() -> None:
    raise ValueError("action")


def test_barrier_states() -> None:
    print(_error(lambda: threading.Barrier(0).parties))
    barrier: threading.Barrier = threading.Barrier(2)
    for how in ["reset", "abort", "pass"]:
        waiter: _Waiter = _Waiter(barrier)
        waiter.start()
        _until_waiting(barrier, 1)
        if how == "reset":
            barrier.reset()
        elif how == "abort":
            barrier.abort()
        else:
            barrier.wait()
        waiter.join()
        print(how, waiter.outcome, barrier.broken, barrier.n_waiting)
        if how == "abort":
            print(_error(lambda: barrier.wait()))
            barrier.reset()
    print(_error(lambda: barrier.wait(0.01)), barrier.broken)
    barrier.reset()
    limited: threading.Barrier = threading.Barrier(2, None, 0.01)
    print(_error(lambda: limited.wait()), limited.broken)
    failing: threading.Barrier = threading.Barrier(1, _explode)
    print(_error(lambda: failing.wait()), failing.broken, _error(lambda: failing.wait()))
    failing.abort()
    failing.reset()
    print(failing.broken)


def _set_daemon(t: threading.Thread) -> None:
    t.daemon = True


def test_thread_states() -> None:
    idle: threading.Thread = threading.Thread()
    idle.start()
    idle.join()
    print(idle.is_alive(), _error(lambda: idle.start()))
    gate: threading.Event = threading.Event()
    seen: list[int | None] = []

    def body() -> None:
        gate.wait()
        seen.append(threading.get_ident())

    t: threading.Thread = threading.Thread(target=body, name="named", daemon=True)
    print(t.ident, t.native_id, t.daemon, t.is_alive(), _error(lambda: t.join()))
    t.start()
    t.join(0.01)
    print(t.is_alive(), t.name, _error(lambda: _set_daemon(t)), threading.active_count() >= 2)
    gate.set()
    t.join()
    print(t.is_alive(), seen == [t.ident])


def _never() -> None:
    print("never")


def test_unregister() -> None:
    f: Callable[[], None] = _never
    atexit.unregister(f)
    atexit.register(f)
    atexit.register(f)
    atexit.unregister(f)
    g: Callable[[], None] = lambda: None
    atexit.unregister(g)
    print("unregistered")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lock_timeouts, test_lock_timeouts.__name__)
    registry.add_test_method(test_condition_misuse, test_condition_misuse.__name__)
    registry.add_test_method(test_semaphore_misuse, test_semaphore_misuse.__name__)
    registry.add_test_method(test_barrier_states, test_barrier_states.__name__)
    registry.add_test_method(test_thread_states, test_thread_states.__name__)
    registry.add_test_method(test_unregister, test_unregister.__name__)
