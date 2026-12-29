# natpy-test: kind=case expect=run
# summary: wait(FIRST_COMPLETED) and as_completed(), with and without a timeout, called while no future is done yet:
#          both have to sleep and look again when one finishes.
# exercises: runtime/python/natpy_stdlib/concurrent/futures.py; the waiting loops of concurrent/futures.py

from __future__ import annotations

import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from threading import Event, Thread

from test_registry import ITestRegistry


def _set_soon(event: Event) -> Thread:
    def later() -> None:
        time.sleep(0.05)
        event.set()

    thread = Thread(target=later)
    thread.start()
    return thread


def test_wait_for_the_first_of_blocked_tasks() -> None:
    first = Event()
    second = Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(lambda: first.wait(10.0))
        b = pool.submit(lambda: second.wait(10.0))
        opener = _set_soon(first)
        done, not_done = wait([a, b], return_when=FIRST_COMPLETED)
        assert a in done and b in not_done
        second.set()
        opener.join()


def _drain(timeout: float | None) -> list[bool]:
    gate = Event()
    results: list[bool] = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(lambda: gate.wait(10.0))
        opener = _set_soon(gate)
        for f in as_completed([future], timeout=timeout):
            results.append(f.result())
        opener.join()
    return results


def test_as_completed_of_a_blocked_task() -> None:
    assert _drain(None) == [True]
    assert _drain(10.0) == [True]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_wait_for_the_first_of_blocked_tasks, test_wait_for_the_first_of_blocked_tasks.__name__)
    registry.add_test_method(test_as_completed_of_a_blocked_task, test_as_completed_of_a_blocked_task.__name__)
