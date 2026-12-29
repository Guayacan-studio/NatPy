# natpy-test: kind=case expect=run
# summary: Condition.wait() and wait_for() without a timeout, called before anyone notifies: the thread sleeps, and
#          wait_for() sleeps again when it wakes and its predicate is still false.
# exercises: runtime/python/natpy_stdlib/threading.py; docs/03-semantics/concurrency.md

from __future__ import annotations

from threading import Condition, Event, Lock, Thread

from test_registry import ITestRegistry

_level: list[int] = [0]


def test_wait_sleeps_until_notified() -> None:
    cond = Condition(Lock())
    holding = Event()
    results: list[bool] = []

    def waiter() -> None:
        with cond:
            holding.set()
            results.append(cond.wait())

    thread = Thread(target=waiter)
    thread.start()
    holding.wait()
    # The waiter gives the lock up only inside wait(), so whoever gets it now finds the waiter asleep.
    with cond:
        assert results == []
        cond.notify()
    thread.join()
    assert results == [True]


def test_wait_for_sleeps_again_while_the_predicate_is_false() -> None:
    cond = Condition(Lock())
    holding = Event()
    checks: list[int] = []
    _level[0] = 0

    def ready() -> bool:
        checks.append(_level[0])
        return _level[0] >= 2

    def waiter() -> None:
        with cond:
            holding.set()
            assert cond.wait_for(ready)

    thread = Thread(target=waiter)
    thread.start()
    holding.wait()
    with cond:
        _level[0] = 1
        cond.notify()
    # Once the second check is recorded the waiter is asleep again as soon as the lock is free.
    checked = False
    while not checked:
        with cond:
            checked = len(checks) == 2
            if checked:
                _level[0] = 2
                cond.notify()
    thread.join()
    assert checks == [0, 1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_wait_sleeps_until_notified, test_wait_sleeps_until_notified.__name__)
    registry.add_test_method(test_wait_for_sleeps_again_while_the_predicate_is_false,
                             test_wait_for_sleeps_again_while_the_predicate_is_false.__name__)
