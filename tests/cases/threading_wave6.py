# natpy-test: kind=case expect=run
# summary: threading -- Lock / RLock / Thread / Event (Wave 6). Native OS
#          threads (std::thread), no GIL. Oracle-differential: every case
#          here is deterministic on both engines -- a Lock round-trip,
#          `with lock:`, RLock re-entrancy, Event set/clear/wait, and N
#          threads incrementing a Lock-guarded shared counter to an exact
#          total (CPython reaches the same total via the GIL; NatPy via a
#          real std::mutex).
# exercises: runtime/python/natpy_stdlib/threading.py; docs/03-semantics/concurrency.md

from __future__ import annotations

import threading
import time
from threading import Lock, RLock, Thread, Event, get_ident, active_count
from natpy import __emit_cpp__
from test_registry import ITestRegistry


# --- shared state for the threaded cases (module-level so worker bodies
#     reach it without closure capture; closure capture is exercised
#     explicitly in test_thread_target_closure_binds_args) ---------------
_counter: list[int] = [0]
_evt_observed: list[bool] = [False]
_ident_box: list[int] = [0]
_sub_result: list[int] = [0]
_lam_box: list[int] = [0]


# --- Lock -----------------------------------------------------------------

def test_lock_acquire_release_locked() -> None:
    lk: Lock = Lock()
    assert not lk.locked()
    assert lk.acquire()
    assert lk.locked()
    lk.release()
    assert not lk.locked()


def test_lock_double_release_raises() -> None:
    lk: Lock = Lock()
    lk.acquire()
    lk.release()
    raised: bool = False
    try:
        lk.release()
    except RuntimeError:
        raised = True
    assert raised


def test_lock_with_statement_releases_on_exit() -> None:
    lk: Lock = Lock()
    with lk:
        assert lk.locked()
    assert not lk.locked()


def test_lock_nonblocking_on_held_returns_false() -> None:
    lk: Lock = Lock()
    lk.acquire()
    assert lk.acquire(blocking=False) == False
    lk.release()
    assert lk.acquire(blocking=False) == True
    lk.release()


# --- RLock --------------------------------------------------------------

def test_rlock_same_thread_reentrant() -> None:
    rl: RLock = RLock()
    assert rl.acquire()
    assert rl.acquire()
    assert rl.locked()
    rl.release()
    assert rl.locked()
    rl.release()
    assert not rl.locked()


def test_rlock_with_nested() -> None:
    rl: RLock = RLock()
    with rl:
        with rl:
            assert rl.locked()
    assert not rl.locked()


def test_rlock_release_unowned_raises() -> None:
    rl: RLock = RLock()
    raised: bool = False
    try:
        rl.release()
    except RuntimeError:
        raised = True
    assert raised


# --- Event -----------------------------------------------------------

def test_event_set_is_set_clear() -> None:
    e: Event = Event()
    assert not e.is_set()
    e.set()
    assert e.is_set()
    assert e.wait(0.0)
    e.clear()
    assert not e.is_set()


def test_event_wait_timeout_on_unset_returns_false() -> None:
    e: Event = Event()
    assert e.wait(0.01) == False


def test_event_cross_thread_observes_set() -> None:
    e: Event = Event()
    _evt_observed[0] = False

    def waiter() -> None:
        e.wait()
        _evt_observed[0] = e.is_set()

    t: Thread = Thread(target=waiter)
    t.start()
    e.set()
    t.join()
    assert _evt_observed[0] == True


# --- Thread ----------------------------------------------------------

def test_threads_increment_shared_counter() -> None:
    _counter[0] = 0
    guard: Lock = Lock()

    def worker() -> None:
        i: int = 0
        while i < 500:
            with guard:
                _counter[0] = _counter[0] + 1
            i += 1

    threads: list[Thread] = []
    n: int = 0
    while n < 8:
        t: Thread = Thread(target=worker)
        threads.append(t)
        t.start()
        n += 1
    for joinable in threads:
        joinable.join()
    assert _counter[0] == 4000


class _AddWorker(Thread):
    """Subclass that overrides `run` -- `start()` must dispatch through the
    virtual `run()`, so this override (not the empty default) executes."""

    def run(self) -> None:
        _sub_result[0] = _sub_result[0] + 42


def test_thread_subclass_run_override() -> None:
    _sub_result[0] = 0
    t: _AddWorker = _AddWorker()
    t.start()
    t.join()
    assert _sub_result[0] == 42


def _add_to_box(a: int, b: int) -> None:
    _lam_box[0] = a + b


def test_thread_target_closure_binds_args() -> None:
    _lam_box[0] = 0
    x: int = 15
    y: int = 27
    t: Thread = Thread(target=lambda: _add_to_box(x, y))
    t.start()
    t.join()
    assert _lam_box[0] == 42


def _pass() -> None:
    pass


def test_thread_ident_set_after_start() -> None:
    t: Thread = Thread(target=_pass)
    assert t.ident is None
    assert t.native_id is None
    t.start()
    t.join()
    assert t.ident is not None
    assert t.native_id is not None


def test_thread_name_default_and_settable() -> None:
    a: Thread = Thread(target=_pass, name="worker-x")
    assert a.name == "worker-x"
    a.name = "renamed"
    assert a.name == "renamed"
    b: Thread = Thread(target=_pass)
    assert len(b.name) > 0


def test_thread_daemon_flag() -> None:
    t: Thread = Thread(target=_pass)
    assert t.daemon == False
    t.daemon = True
    assert t.daemon == True


def test_thread_start_twice_raises() -> None:
    t: Thread = Thread(target=_pass)
    t.start()
    t.join()
    raised: bool = False
    try:
        t.start()
    except RuntimeError:
        raised = True
    assert raised


def test_is_alive_transitions() -> None:
    e: Event = Event()

    def block_until_set() -> None:
        e.wait()

    t: Thread = Thread(target=block_until_set)
    assert not t.is_alive()
    t.start()
    assert t.is_alive()
    e.set()
    t.join()
    assert not t.is_alive()


# --- module-level helpers ------------------------------------------------

def test_get_ident_differs_across_threads() -> None:
    main_id: int = get_ident()
    _ident_box[0] = main_id

    def grab() -> None:
        _ident_box[0] = get_ident()

    t: Thread = Thread(target=grab)
    t.start()
    t.join()
    assert _ident_box[0] != main_id
    assert get_ident() == main_id


def test_active_count_at_least_one() -> None:
    assert active_count() >= 1
    assert threading.active_count() >= 1


# --- join and target lifetime ---------------------------------------------

def test_join_waits_for_a_daemon() -> None:
    done: list[int] = []

    def slow() -> None:
        time.sleep(0.05)
        done.append(1)

    t: Thread = Thread(target=slow, daemon=True)
    t.start()
    t.join()
    assert done == [1]
    assert not t.is_alive()
    t.join()


def test_timed_join_of_a_daemon() -> None:
    gate: Event = Event()

    def wait_gate() -> None:
        gate.wait()

    t: Thread = Thread(target=wait_gate, daemon=True)
    t.start()
    t.join(0.01)
    assert t.is_alive()
    gate.set()
    t.join(30.0)
    assert not t.is_alive()


def _join_error(t: Thread, timeout: float | None) -> str:
    try:
        t.join(timeout)
    except RuntimeError as e:
        return str(e)
    return ""


def test_join_errors() -> None:
    assert _join_error(Thread(target=lambda: None), None) == "cannot join thread before it is started"
    assert _join_error(Thread(target=lambda: None, daemon=True), 0.1) == "cannot join thread before it is started"
    box: list[Thread] = []
    errors: list[str] = []

    def join_self() -> None:
        errors.append(_join_error(box[0], None))

    box.append(Thread(target=join_self))
    box[0].start()
    box[0].join()
    assert errors == ["cannot join current thread"]


class _JoinsInDel(Thread):
    log: list[str]
    gate: Event

    def __init__(self, log: list[str], gate: Event) -> None:
        super().__init__()
        self.log = log
        self.gate = gate

    def run(self) -> None:
        self.gate.wait()

    def __del__(self) -> None:
        self.log.append(_join_error(self, None))


def test_last_reference_released_by_the_thread() -> None:
    # Its `__del__` runs on the thread itself, or on a collector thread once the thread is over: neither may block.
    log: list[str] = []
    gate: Event = Event()

    def leave_running() -> None:
        _JoinsInDel(log, gate).start()

    leave_running()
    gate.set()
    last: Thread = Thread(target=lambda: None)
    last.start()
    last.join()
    for _ in range(200):
        if len(log) > 0:
            break
        time.sleep(0.005)
    assert len(log) == 0 or log[0].lower() in ["", "cannot join current thread"]


def test_several_threads_join_one() -> None:
    gate: Event = Event()

    def wait_gate() -> None:
        gate.wait()

    t: Thread = Thread(target=wait_gate)
    t.start()

    def join_it() -> None:
        t.join()

    joiners: list[Thread] = [Thread(target=join_it) for _ in range(4)]
    for j in joiners:
        j.start()
    gate.set()
    for j in joiners:
        j.join()
    assert not t.is_alive()


_released: list[int] = []


class Payload:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def __del__(self) -> None:
        _released.append(self.n)

    def work(self) -> None:
        pass

    def fail(self) -> None:
        raise ValueError("ends the thread")


def _run_payloads(kept: list[Thread]) -> None:
    kept.append(Thread(target=Payload(1).work))
    kept.append(Thread(target=Payload(2).fail))
    for t in kept:
        t.start()
        t.join()


def test_finished_thread_releases_its_target() -> None:
    kept: list[Thread] = []
    _run_payloads(kept)
    __emit_cpp__("#if !defined(NATPY_RT_NO_GC)\n    for (int i = 0; i < 4; ++i) sgcl::collector::force_collect(true);\n#endif")
    assert len(kept) == 2
    assert sorted(_released) == [1, 2]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_lock_acquire_release_locked, test_lock_acquire_release_locked.__name__)
    registry.add_test_method(test_lock_double_release_raises, test_lock_double_release_raises.__name__)
    registry.add_test_method(test_lock_with_statement_releases_on_exit, test_lock_with_statement_releases_on_exit.__name__)
    registry.add_test_method(test_lock_nonblocking_on_held_returns_false, test_lock_nonblocking_on_held_returns_false.__name__)
    registry.add_test_method(test_rlock_same_thread_reentrant, test_rlock_same_thread_reentrant.__name__)
    registry.add_test_method(test_rlock_with_nested, test_rlock_with_nested.__name__)
    registry.add_test_method(test_rlock_release_unowned_raises, test_rlock_release_unowned_raises.__name__)
    registry.add_test_method(test_event_set_is_set_clear, test_event_set_is_set_clear.__name__)
    registry.add_test_method(test_event_wait_timeout_on_unset_returns_false, test_event_wait_timeout_on_unset_returns_false.__name__)
    registry.add_test_method(test_event_cross_thread_observes_set, test_event_cross_thread_observes_set.__name__)
    registry.add_test_method(test_threads_increment_shared_counter, test_threads_increment_shared_counter.__name__)
    registry.add_test_method(test_thread_subclass_run_override, test_thread_subclass_run_override.__name__)
    registry.add_test_method(test_thread_target_closure_binds_args, test_thread_target_closure_binds_args.__name__)
    registry.add_test_method(test_thread_ident_set_after_start, test_thread_ident_set_after_start.__name__)
    registry.add_test_method(test_thread_name_default_and_settable, test_thread_name_default_and_settable.__name__)
    registry.add_test_method(test_thread_daemon_flag, test_thread_daemon_flag.__name__)
    registry.add_test_method(test_thread_start_twice_raises, test_thread_start_twice_raises.__name__)
    registry.add_test_method(test_is_alive_transitions, test_is_alive_transitions.__name__)
    registry.add_test_method(test_get_ident_differs_across_threads, test_get_ident_differs_across_threads.__name__)
    registry.add_test_method(test_active_count_at_least_one, test_active_count_at_least_one.__name__)
    registry.add_test_method(test_join_waits_for_a_daemon, test_join_waits_for_a_daemon.__name__)
    registry.add_test_method(test_timed_join_of_a_daemon, test_timed_join_of_a_daemon.__name__)
    registry.add_test_method(test_join_errors, test_join_errors.__name__)
    registry.add_test_method(test_last_reference_released_by_the_thread,
                             test_last_reference_released_by_the_thread.__name__)
    registry.add_test_method(test_several_threads_join_one, test_several_threads_join_one.__name__)
    registry.add_test_method(test_finished_thread_releases_its_target, test_finished_thread_releases_its_target.__name__)
