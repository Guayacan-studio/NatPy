# natpy-test: kind=case expect=run
# summary: the stdlib context managers (Lock, RLock, Condition, Semaphore, open files, ZipFile, TemporaryDirectory) never swallow an exception, so a function whose every path returns inside `with` is not "missing a return statement"
# exercises: 03-semantics/control-flow.md, 02-runtime-library/threading.md

from __future__ import annotations
from threading import Condition, Lock, RLock, Semaphore

from test_registry import ITestRegistry


class Counter:
    _lock: Lock
    _rlock: RLock
    _cond: Condition
    _sem: Semaphore
    _value: int

    def __init__(self) -> None:
        self._lock = Lock()
        self._rlock = RLock()
        self._cond = Condition()
        self._sem = Semaphore(1)
        self._value = 7

    def under_lock(self) -> int:
        with self._lock:
            return self._value

    def under_rlock(self) -> int:
        with self._rlock:
            return self._value + 1

    def under_condition(self) -> int:
        with self._cond:
            return self._value + 2

    def under_semaphore(self) -> int:
        with self._sem:
            return self._value + 3

    def maybe(self, flag: bool) -> int | None:
        with self._lock:
            if flag:
                return None
            return self._value


def test_return_inside_with_of_a_stdlib_manager() -> None:
    c = Counter()
    assert c.under_lock() == 7
    assert c.under_rlock() == 8
    assert c.under_condition() == 9
    assert c.under_semaphore() == 10
    assert c.maybe(True) is None
    assert c.maybe(False) == 7
    # the lock is released after each return
    assert c._lock.acquire(False)
    c._lock.release()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_return_inside_with_of_a_stdlib_manager, test_return_inside_with_of_a_stdlib_manager.__name__)
