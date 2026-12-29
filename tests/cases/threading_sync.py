# natpy-test: kind=case expect=run
# summary: threading synchronization primitives -- Condition (producer/consumer, wait_for,
#          notify(n), wait timeout, RLock re-entrancy kept across wait, un-acquired errors),
#          Semaphore (a max-in-flight bound), BoundedSemaphore over-release, Barrier (phases,
#          distinct arrival indexes, action, arrivals during the action joining the next
#          generation, abort/reset and BrokenBarrierError), and
#          Thread.join(timeout) on a still-running thread. Oracle-differential: every check
#          is order-independent.
# exercises: runtime/python/natpy_stdlib/threading.py; docs/03-semantics/concurrency.md

from __future__ import annotations

from threading import (Barrier, BoundedSemaphore, BrokenBarrierError, Condition, Event, Lock, RLock, Semaphore,
                       Thread)

import time

from test_registry import ITestRegistry


_queue: list[int] = []
_consumed: list[int] = []
_in_flight: list[int] = [0, 0]
_indexes: list[int] = []
_phase_log: list[int] = []
_actions: list[int] = [0]
_broken_seen: list[int] = [0]


def test_condition_producer_consumer() -> None:
    _queue.clear()
    _consumed.clear()
    cond = Condition()

    def consumer() -> None:
        taken: int = 0
        while taken < 20:
            with cond:
                cond.wait_for(lambda: len(_queue) > 0)
                _consumed.append(_queue.pop(0))
            taken += 1

    t = Thread(target=consumer)
    t.start()
    for i in range(20):
        with cond:
            _queue.append(i)
            cond.notify()
    t.join()
    assert _consumed == list(range(20))


def test_condition_timeouts_and_errors() -> None:
    cond = Condition(Lock())
    with cond:
        assert not cond.wait(0.02)
        assert not cond.wait_for(lambda: False, 0.02)
        assert cond.wait_for(lambda: True)
    try:
        cond.wait(0.01)
        assert False
    except RuntimeError:
        pass
    try:
        cond.notify()
        assert False
    except RuntimeError:
        pass
    reentrant = Condition(RLock())
    with reentrant:
        with reentrant:
            assert not reentrant.wait(0.01)
        reentrant.notify_all()


def test_condition_notify_counts() -> None:
    cond = Condition()
    woke = [0]
    ready = [0]
    go = Event()

    def waiter() -> None:
        with cond:
            ready[0] = ready[0] + 1
            if ready[0] == 3:
                go.set()
            if cond.wait(5.0):
                woke[0] = woke[0] + 1

    threads = [Thread(target=waiter) for _ in range(3)]
    for t in threads:
        t.start()
    go.wait(5.0)
    with cond:
        cond.notify(2)
    with cond:
        cond.notify_all()
    for t in threads:
        t.join()
    assert woke[0] == 3


def test_semaphore_bounds_concurrency() -> None:
    _in_flight[0] = 0
    _in_flight[1] = 0
    sem = Semaphore(2)
    guard = Lock()

    def worker() -> None:
        with sem:
            with guard:
                _in_flight[0] = _in_flight[0] + 1
                if _in_flight[0] > _in_flight[1]:
                    _in_flight[1] = _in_flight[0]
            Event().wait(0.01)
            with guard:
                _in_flight[0] = _in_flight[0] - 1

    threads = [Thread(target=worker) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 1 <= _in_flight[1] <= 2
    assert sem.acquire(blocking=False)
    assert sem.acquire(timeout=0.01)
    assert not sem.acquire(blocking=False)
    sem.release(2)
    try:
        Semaphore(-1)
        assert False
    except ValueError:
        pass


def test_bounded_semaphore() -> None:
    sem = BoundedSemaphore(1)
    assert sem.acquire()
    sem.release()
    try:
        sem.release()
        assert False
    except ValueError as e:
        assert str(e) == "Semaphore released too many times"
    plain = Semaphore(1)
    plain.release()
    assert plain.acquire(blocking=False)
    assert plain.acquire(blocking=False)


def test_barrier_phases() -> None:
    _indexes.clear()
    _phase_log.clear()
    _actions[0] = 0
    guard = Lock()

    def on_phase() -> None:
        _actions[0] = _actions[0] + 1

    barrier = Barrier(3, action=on_phase)
    assert barrier.parties == 3
    assert not barrier.broken

    def party() -> None:
        for phase in range(2):
            index = barrier.wait()
            with guard:
                _indexes.append(index)
                _phase_log.append(phase)

    threads = [Thread(target=party) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(_indexes) == [0, 0, 1, 1, 2, 2]
    assert sorted(_phase_log) == [0, 0, 0, 1, 1, 1]
    assert _actions[0] == 2
    assert barrier.n_waiting == 0


_late_counter: list[int] = [0]


def _slow_action() -> None:
    _late_counter[0] = _late_counter[0] + 1
    time.sleep(0.1)


def test_barrier_arrivals_during_action() -> None:
    _late_counter[0] = 0
    barrier = Barrier(2, _slow_action)
    results: list[int] = []
    guard = Lock()

    def worker() -> None:
        i = barrier.wait()
        with guard:
            results.append(i)

    threads: list[Thread] = []
    for _ in range(4):
        t = Thread(target=worker)
        threads.append(t)
        t.start()
        time.sleep(0.02)
    for t in threads:
        t.join()
    assert sorted(results) == [0, 0, 1, 1]
    assert _late_counter[0] == 2


def test_barrier_abort_and_reset() -> None:
    _broken_seen[0] = 0
    barrier = Barrier(2)

    def lone() -> None:
        try:
            barrier.wait()
        except BrokenBarrierError:
            _broken_seen[0] = _broken_seen[0] + 1

    t = Thread(target=lone)
    t.start()
    while barrier.n_waiting < 1:
        Event().wait(0.001)
    barrier.abort()
    t.join()
    assert _broken_seen[0] == 1
    assert barrier.broken
    try:
        barrier.wait()
        assert False
    except BrokenBarrierError:
        pass
    barrier.reset()
    assert not barrier.broken
    timed = Barrier(2, timeout=0.02)
    try:
        timed.wait()
        assert False
    except BrokenBarrierError:
        pass
    assert timed.broken


def test_join_timeout_on_running_thread() -> None:
    gate = Event()
    t = Thread(target=lambda: gate.wait(5.0))
    t.start()
    t.join(timeout=0.02)
    assert t.is_alive()
    gate.set()
    t.join(timeout=5.0)
    assert not t.is_alive()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_condition_producer_consumer, test_condition_producer_consumer.__name__)
    registry.add_test_method(test_condition_timeouts_and_errors, test_condition_timeouts_and_errors.__name__)
    registry.add_test_method(test_condition_notify_counts, test_condition_notify_counts.__name__)
    registry.add_test_method(test_semaphore_bounds_concurrency, test_semaphore_bounds_concurrency.__name__)
    registry.add_test_method(test_bounded_semaphore, test_bounded_semaphore.__name__)
    registry.add_test_method(test_barrier_phases, test_barrier_phases.__name__)
    registry.add_test_method(test_barrier_arrivals_during_action, test_barrier_arrivals_during_action.__name__)
    registry.add_test_method(test_barrier_abort_and_reset, test_barrier_abort_and_reset.__name__)
    registry.add_test_method(test_join_timeout_on_running_thread, test_join_timeout_on_running_thread.__name__)
