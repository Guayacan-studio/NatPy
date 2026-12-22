"""threading -- native OS threads and their synchronization primitives.

NatPy's threading model is **native OS threads** (05-stdlib/modules.md's
`threading` row; full design record in
[docs/03-semantics/concurrency.md](../../../docs/03-semantics/concurrency.md)):

- `threading.Thread`  lowers to a real `std::thread`.
- `threading.Lock`    is a `std::timed_mutex` plus a held flag.
- `threading.RLock`   is a `std::recursive_timed_mutex` plus owner/depth
  bookkeeping.
- `threading.Event`   is a `std::mutex` + `std::condition_variable` + a
  `bool`.
- `threading.Condition`, `Semaphore`/`BoundedSemaphore` and `Barrier` are
  `std::mutex` + `std::condition_variable` state machines.

All of them are backed by raw C++ standard-library fields declared in the
class body via `__emit_cpp__` (the same pattern `random.py`'s `Random`
uses for its `_engine`), with the operations themselves in
`<natpy_rt/threading.h>`.

**Deviations from CPython -- read before relying on observable behavior:**

- **No GIL.** CPython's threads are cooperatively serialized by the global
  interpreter lock: only one thread runs Python bytecode at a time.
  NatPy compiles to native code with no interpreter and no GIL, so two
  `Thread`s genuinely run in parallel on separate cores. Code that was
  *accidentally* correct only because the GIL made a `+=` or a
  list-append atomic is a real race here -- guard shared mutable state
  with a `Lock`. Conversely, CPU-bound threaded NatPy code actually
  scales across cores, which CPython's cannot.
- **No `args` / `kwargs` on `Thread`.** NatPy has no heterogeneous
  `*args` static shape (known-gaps.md gap 1). Bind arguments with a
  zero-arg closure instead -- idiomatic, and sound under NatPy's
  by-value closure capture (control-flow.md §2):
  `Thread(target=lambda: work(x, y))`.
- **Process-exit semantics.** At process exit NatPy waits for every
  started, non-daemon `Thread` to finish (matching CPython's "wait for all
  non-daemon threads"), before the `atexit` callbacks run, through a
  registry the last `natpy_rt_process_shutdown` drains. Daemon threads
  are `detach()`ed at `start()` and are *not* waited for -- they may be
  cut off mid-execution when `main` returns, exactly as CPython documents
  for daemon threads.
- **`Lock.release()` from a non-owning thread is undefined.** CPython's
  non-recursive `Lock` permits release from any thread; a `std::mutex`
  does not. `RLock.release()` *is* owner-checked and raises
  `RuntimeError` off-owner, matching CPython.
- **`current_thread()` / `main_thread()` are not provided** (deferred):
  materializing a real `Thread` object for a thread this module did not
  spawn is fiddly and no call site needs it. Use `get_ident()`.
- **`Thread.join(timeout=...)`** waits on a completion signal; a
  timed-out join leaves the thread running and returns, exactly like
  CPython -- check `is_alive()` afterwards.
- **`Condition` over a `Lock` checks only that the lock is held**, not
  that the caller holds it (a `Lock` is not owner-tracked); over an
  `RLock` (the default) it is owner-checked as in CPython.

Out of scope entirely: `Timer`, `local` (thread-local storage),
`settrace`/`setprofile`, `stack_size`, `excepthook`, and the
`daemon`/`group` niceties beyond what is listed above.
"""
from __future__ import annotations

from typing import Callable

from natpy import __cpp_include__, __emit_cpp__, __noexcept__


# `<natpy_rt/threading.h>` renders into this module's *header* (the raw
# `NatpyLock`/`NatpyRLock`/`NatpyEvent`/`NatpyThread` fields below are part
# of each class definition), so `cpp_only=False`.
__cpp_include__("<natpy_rt/threading.h>", cpp_only=False)


class Lock:
    """A non-recursive mutex, backed by `std::timed_mutex`.

    Not owner-checked and not recursive, matching CPython's `Lock`: a
    second `acquire()` on the same thread deadlocks, and `release()` may
    only meaningfully be paired with an `acquire()` on the *same* thread
    (see the module docstring's non-owner-release deviation).
    """

    __emit_cpp__("protected: NatPy::rt::NatpyLock _l;\n\npublic:")

    def acquire(self, blocking: bool = True, timeout: float = -1.0) -> bool:
        """Acquire the lock. With `blocking=False`, return immediately:
        `True` if acquired, `False` otherwise (`timeout` must not be given
        a non-default value in that case, matching CPython -- not enforced
        here). With `timeout >= 0`, block at most `timeout` seconds.
        Returns whether the lock was acquired.
        """
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_lock_acquire(this->_l, blocking, timeout)")

    def release(self) -> None:
        """Release the lock. Raises `RuntimeError` if it is not held
        (CPython: `RuntimeError: release unlocked lock`).
        """
        if not __emit_cpp__[bool]("NatPy::rt::natpy_rt_lock_release(this->_l)"):
            raise RuntimeError("release unlocked lock")

    def locked(self) -> bool:
        """Return whether the lock is currently held by some thread."""
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_lock_locked(this->_l)")

    def __enter__(self) -> bool:
        self.acquire()
        return True

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.release()


class RLock:
    """A reentrant mutex, backed by `std::recursive_timed_mutex`.

    The owning thread may `acquire()` it repeatedly; it is only free again
    after a matching number of `release()` calls. `release()` from a
    thread that does not own the lock raises `RuntimeError`, matching
    CPython.
    """

    __emit_cpp__("protected: NatPy::rt::NatpyRLock _l;\n\npublic:")

    def acquire(self, blocking: bool = True, timeout: float = -1.0) -> bool:
        """See `Lock.acquire`. A recursive acquire by the owning thread
        always succeeds immediately.
        """
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_rlock_acquire(this->_l, blocking, timeout)")

    def release(self) -> None:
        """Release one level of ownership. Raises `RuntimeError` if the
        calling thread does not own the lock (CPython: `RuntimeError:
        cannot release un-acquired lock`).
        """
        if not __emit_cpp__[bool]("NatPy::rt::natpy_rt_rlock_release(this->_l)"):
            raise RuntimeError("cannot release un-acquired lock")

    def locked(self) -> bool:
        """Return whether the lock is currently held by any thread."""
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_rlock_locked(this->_l)")

    def _release_all(self) -> int:
        return __emit_cpp__[int]("NatPy::rt::natpy_rt_rlock_release_all(this->_l)")

    def _reacquire(self, depth: int) -> None:
        __emit_cpp__("NatPy::rt::natpy_rt_rlock_reacquire(this->_l, depth);")

    def _is_owned(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_rlock_is_owned(this->_l)")

    def __enter__(self) -> bool:
        self.acquire()
        return True

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.release()


class Event:
    """A one-bit condition flag threads can wait on, backed by
    `std::mutex` + `std::condition_variable` + `bool`.
    """

    __emit_cpp__("protected: NatPy::rt::NatpyEvent _e;\n\npublic:")

    def is_set(self) -> bool:
        """Return `True` iff the internal flag is set."""
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_event_is_set(this->_e)")

    def set(self) -> None:
        """Set the internal flag to true and wake every waiting thread."""
        __emit_cpp__("NatPy::rt::natpy_rt_event_set(this->_e);")

    def clear(self) -> None:
        """Reset the internal flag to false. Subsequent `wait()` calls
        block again until `set()` is called.
        """
        __emit_cpp__("NatPy::rt::natpy_rt_event_clear(this->_e);")

    def wait(self, timeout: float | None = None) -> bool:
        """Block until the flag is true, or until `timeout` seconds have
        elapsed. Returns the flag value on return (`True` unless a finite
        `timeout` expired first), matching CPython.
        """
        if timeout is None:
            return __emit_cpp__[bool]("NatPy::rt::natpy_rt_event_wait(this->_e, false, 0.0)")
        real_timeout: float = timeout
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_event_wait(this->_e, true, real_timeout)")


class Condition:
    """A condition variable over a `Lock` or an `RLock` (a fresh `RLock` by default).

    `wait()` releases the lock completely (every level of an `RLock`), blocks until
    `notify()`/`notify_all()` or the timeout, and reacquires it. Waiters wake in arrival
    order: `notify(n)` wakes the `n` that have waited longest.
    """

    __emit_cpp__("protected: NatPy::rt::NatpyCondition _c;\n\npublic:")

    _lock: Lock | None
    _rlock: RLock | None

    def __init__(self, lock: Lock | RLock | None = None) -> None:
        self._lock = None
        self._rlock = None
        if lock is None:
            self._rlock = RLock()
        elif isinstance(lock, Lock):
            self._lock = lock
        else:
            self._rlock = lock

    def acquire(self, blocking: bool = True, timeout: float = -1.0) -> bool:
        if self._lock is not None:
            return self._lock.acquire(blocking, timeout)
        if self._rlock is not None:
            return self._rlock.acquire(blocking, timeout)
        return False

    def release(self) -> None:
        if self._lock is not None:
            self._lock.release()
        elif self._rlock is not None:
            self._rlock.release()

    def __enter__(self) -> bool:
        return self.acquire()

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.release()

    def _release_save(self) -> int:
        if self._lock is not None:
            if not self._lock.locked():
                raise RuntimeError("cannot wait on un-acquired lock")
            self._lock.release()
            return 1
        rlock = self._rlock
        if rlock is None:
            return 0
        depth = rlock._release_all()
        if depth == 0:
            raise RuntimeError("cannot wait on un-acquired lock")
        return depth

    def _acquire_restore(self, depth: int) -> None:
        if self._lock is not None:
            self._lock.acquire()
            return
        rlock = self._rlock
        if rlock is not None:
            rlock._reacquire(depth)

    def _check_owned(self, what: str) -> None:
        if self._lock is not None:
            if not self._lock.locked():
                raise RuntimeError("cannot " + what + " on un-acquired lock")
            return
        rlock = self._rlock
        if rlock is not None and not rlock._is_owned():
            raise RuntimeError("cannot " + what + " on un-acquired lock")

    def wait(self, timeout: float | None = None) -> bool:
        """Release the lock, wait for a notification or the timeout, reacquire the lock.
        Returns `False` only when the timeout elapsed first.
        """
        self._check_owned("wait")
        ticket: int = __emit_cpp__[int]("static_cast<int64_t>(NatPy::rt::natpy_rt_cond_enqueue(this->_c))")
        depth = self._release_save()
        notified: bool = False
        if timeout is None:
            notified = __emit_cpp__[bool]("NatPy::rt::natpy_rt_cond_wait(this->_c, static_cast<uint64_t>(ticket), false, 0.0)")
        else:
            limit: float = timeout
            notified = __emit_cpp__[bool]("NatPy::rt::natpy_rt_cond_wait(this->_c, static_cast<uint64_t>(ticket), true, limit)")
        self._acquire_restore(depth)
        return notified

    def wait_for(self, predicate: Callable[[], bool], timeout: float | None = None) -> bool:
        """Wait until `predicate()` is true (checked first, then after every wakeup) or the
        timeout elapses; returns the predicate's last value.
        """
        result = predicate()
        if timeout is None:
            while not result:
                self.wait()
                result = predicate()
            return result
        deadline: float = _monotonic() + timeout
        while not result:
            remaining = deadline - _monotonic()
            if remaining <= 0.0:
                break
            self.wait(remaining)
            result = predicate()
        return result

    def notify(self, n: int = 1) -> None:
        """Wake up to `n` threads waiting on this condition (the lock must be held)."""
        self._check_owned("notify")
        __emit_cpp__("NatPy::rt::natpy_rt_cond_notify(this->_c, n);")

    def notify_all(self) -> None:
        """Wake every thread waiting on this condition (the lock must be held)."""
        self._check_owned("notify")
        __emit_cpp__("NatPy::rt::natpy_rt_cond_notify_all(this->_c);")


class Semaphore:
    """A counter `acquire()` decrements, blocking while it is zero, and `release()` increments."""

    __emit_cpp__("protected: NatPy::rt::NatpySemaphore _s;\n\npublic:")

    def __init__(self, value: int = 1) -> None:
        if value < 0:
            raise ValueError("semaphore initial value must be >= 0")
        __emit_cpp__("this->_s.value = value;")

    def acquire(self, blocking: bool = True, timeout: float | None = None) -> bool:
        """Decrement the counter, waiting while it is zero (at most `timeout` seconds).
        Returns whether it was decremented.
        """
        if not blocking and timeout is not None:
            raise ValueError("can't specify timeout for non-blocking acquire")
        if timeout is None:
            return __emit_cpp__[bool]("NatPy::rt::natpy_rt_sem_acquire(this->_s, blocking, false, 0.0)")
        limit: float = timeout
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_sem_acquire(this->_s, blocking, true, limit)")

    def release(self, n: int = 1) -> None:
        """Increment the counter by `n`, waking that many waiting threads."""
        if n < 1:
            raise ValueError("n must be one or more")
        if not __emit_cpp__[bool]("NatPy::rt::natpy_rt_sem_release(this->_s, n)"):
            raise ValueError("Semaphore released too many times")

    def __enter__(self) -> bool:
        return self.acquire()

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.release()


class BoundedSemaphore(Semaphore):
    """A `Semaphore` whose `release()` raises `ValueError` past its initial value."""

    def __init__(self, value: int = 1) -> None:
        super().__init__(value)
        __emit_cpp__("this->_s.bound = value;")


class BrokenBarrierError(RuntimeError):
    """Raised by `Barrier.wait()` when the barrier is broken or reset while waiting."""


class Barrier:
    """A rendezvous for `parties` threads: each `wait()` blocks until all have called it.

    The last thread to arrive runs `action` (if given) before the others are released; an
    exception from `action`, a `wait()` timeout or `abort()` breaks the barrier, and every
    waiter gets `BrokenBarrierError` until `reset()`.
    """

    __emit_cpp__("""
    protected:
        NatPy::rt::NatpyBarrier _b;
        std::function<void()> _action_fn;
        bool _has_action = false;
    public:
    """)

    _parties: int
    _timeout: float | None

    def __init__(self, parties: int, action: Callable[[], None] | None = None, timeout: float | None = None) -> None:
        if parties < 1:
            raise ValueError("parties must be >= 1")
        self._parties = parties
        self._timeout = timeout
        __emit_cpp__("this->_b.parties = parties;")
        if action is not None:
            self._bind_action(action)

    def _bind_action(self, fn: Callable[[], None]) -> None:
        __emit_cpp__("this->_action_fn = fn;\nthis->_has_action = true;")

    def _run_action(self) -> None:
        __emit_cpp__("if (this->_has_action) { this->_action_fn(); }")

    def wait(self, timeout: float | None = None) -> int:
        """Wait for every party; returns this thread's arrival index (0 to `parties - 1`).
        Raises `BrokenBarrierError` if the barrier is or becomes broken.
        """
        limit = timeout if timeout is not None else self._timeout
        index: int = -1
        if limit is None:
            index = __emit_cpp__[int]("NatPy::rt::natpy_rt_barrier_arrive(this->_b, false, 0.0)")
        else:
            seconds: float = limit
            index = __emit_cpp__[int]("NatPy::rt::natpy_rt_barrier_arrive(this->_b, true, seconds)")
        if index < 0:
            raise BrokenBarrierError()
        if index == self._parties - 1:
            try:
                self._run_action()
            except BaseException:
                __emit_cpp__("NatPy::rt::natpy_rt_barrier_finish(this->_b, false);")
                raise
            __emit_cpp__("NatPy::rt::natpy_rt_barrier_finish(this->_b, true);")
        return index

    def reset(self) -> None:
        """Return the barrier to its empty state; threads waiting on it get `BrokenBarrierError`."""
        __emit_cpp__("NatPy::rt::natpy_rt_barrier_reset(this->_b);")

    def abort(self) -> None:
        """Put the barrier into the broken state: current and future `wait()` calls raise."""
        __emit_cpp__("NatPy::rt::natpy_rt_barrier_abort(this->_b);")

    @property
    def parties(self) -> int:
        return self._parties

    @property
    def n_waiting(self) -> int:
        return __emit_cpp__[int]("NatPy::rt::natpy_rt_barrier_waiting(this->_b)")

    @property
    def broken(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_barrier_broken(this->_b)")


@__noexcept__
def _monotonic() -> float:
    return __emit_cpp__[float]("NatPy::rt::natpy_rt_monotonic()")


def _resolve_thread_name(name: str | None) -> str:
    if name is not None:
        return name
    return "Thread-" + str(__emit_cpp__[int]("NatPy::rt::natpy_rt_thread_next_counter()"))


class Thread:
    """A native OS thread (`std::thread`).

    Use it either by passing a zero-arg `target` callable, or by
    subclassing and overriding `run`:

        class Worker(Thread):
            def run(self) -> None:
                ...

        t = Worker()
        t.start()
        t.join()

    `start()` dispatches through `self.run()` (a real virtual method), so
    a subclass override is honored. There are deliberately no `args` /
    `kwargs` parameters -- bind arguments with a closure
    (`Thread(target=lambda: work(x, y))`); see the module docstring.
    """

    # `_h` owns the std::thread and all cross-thread atomics. `_target_fn`
    # is a raw `std::function<void()>` field: `Callable[[], None]` has no
    # consistent NatPy lowering as a *field*/local-annotation type yet (it
    # renders `std::function<Ref<object>()>` there but `std::function<void()>`
    # as a parameter), so the callable is stored and invoked entirely
    # through `__emit_cpp__`, matching the parameter lowering. `_name` /
    # `_daemon` are ordinary NatPy fields, only ever touched from the
    # thread that owns the `Thread` object.
    __emit_cpp__("""
    protected:
        NatPy::rt::NatpyThread _h;
        std::function<void()> _target_fn;
        bool _has_target = false;
    public:
    """)

    _name: str
    _daemon: bool

    def __init__(self, target: Callable[[], None] | None = None, name: str | None = None, daemon: bool = False) -> None:
        self._name = _resolve_thread_name(name)
        self._daemon = daemon
        if target is not None:
            self._bind_target(target)

    def _bind_target(self, fn: Callable[[], None]) -> None:
        __emit_cpp__("this->_target_fn = fn;\nthis->_has_target = true;")

    def _is_started(self) -> bool:
        return __emit_cpp__[bool]("this->_h.started.load()")

    def _spawn(self) -> bool:
        """Starts the OS thread; `False`, with nothing changed, if the system refuses one."""
        __emit_cpp__("""
        try {
            NatPy::rt::Ref<Thread> __self = NatPy::rt::natpy_self_ref(this);
            this->_h.started.store(true);
            this->_h.daemon.store(this->_daemon);
            NatPy::rt::natpy_rt_thread_active_counter().fetch_add(1);
            std::lock_guard<std::mutex> __guard(this->_h.done_m);
            this->_h.th = std::thread([__self, __exit = this->_h.exit]() mutable {
                {
                    // Released before `finish`: this thread's reference may be the last one.
                    NatPy::rt::Ref<Thread> __owner = std::move(__self);
                    __owner->_h.ident.store(NatPy::rt::natpy_rt_thread_ident());
                    __owner->_h.native.store(static_cast<int64_t>(NatPy::rt::natpy_rt_thread_ident()));
                    try {
                        __owner->run();
                    } catch (...) {
                        // A thread that dies to an exception must not take the
                        // process down; CPython prints it and the thread ends.
                    }
                    NatPy::rt::natpy_rt_thread_active_counter().fetch_sub(1);
                    NatPy::rt::natpy_rt_thread_mark_done(__owner->_h);
                }
                NatPy::rt::natpy_rt_thread_finish(__exit);
            });
            if (this->_daemon) this->_h.th.detach();
            return true;
        } catch (...) {
            NatPy::rt::natpy_rt_thread_active_counter().fetch_sub(1);
            this->_h.started.store(false);
            return false;
        }
        """)

    def _register_nondaemon(self) -> None:
        __emit_cpp__("NatPy::rt::natpy_rt_thread_register_nondaemon(&this->_h);")

    def start(self) -> None:
        """Spawn the OS thread and run `self.run()` on it. Raises
        `RuntimeError` if this `Thread` was already started or the system
        refuses another thread.
        """
        if self._is_started():
            raise RuntimeError("threads can only be started once")
        if __emit_cpp__[bool]("NatPy::rt::natpy_rt_process_finalizing()"):
            raise RuntimeError("can't create new thread at interpreter shutdown")
        if not self._spawn():
            raise RuntimeError("can't start new thread")
        if not self._daemon:
            self._register_nondaemon()

    def run(self) -> None:
        """The thread's body. The default calls the target, if one was
        given, and releases it, so a finished `Thread` keeps nothing the
        target captured alive; a subclass overrides this instead.
        """
        __emit_cpp__("""
        if (this->_has_target) {
            this->_has_target = false;
            std::function<void()> __target = std::move(this->_target_fn);
            this->_target_fn = nullptr;
            __target();
        }
        """)

    def join(self, timeout: float | None = None) -> None:
        """Wait for the thread to finish. With `timeout`, wait at most
        that many seconds and then return regardless -- check `is_alive()`
        afterwards. Raises `RuntimeError` for a thread that was not started
        and for the calling thread itself.
        """
        if not self._is_started():
            raise RuntimeError("cannot join thread before it is started")
        if __emit_cpp__[bool]("NatPy::rt::natpy_rt_thread_is_current(this->_h)"):
            raise RuntimeError("cannot join current thread")
        if timeout is None:
            __emit_cpp__("NatPy::rt::natpy_rt_thread_join(this->_h);")
            return
        real_timeout: float = timeout
        __emit_cpp__("""
        if (NatPy::rt::natpy_rt_thread_wait_done(this->_h, real_timeout)) {
            NatPy::rt::natpy_rt_thread_join(this->_h);
        }
        """)

    def is_alive(self) -> bool:
        """Return `True` iff the thread has been started and its `run()`
        has not yet returned.
        """
        return __emit_cpp__[bool]("this->_h.started.load() && !this->_h.done.load()")

    @property
    def name(self) -> str:
        return self._name

    @name.setter
    def name(self, value: str) -> None:
        self._name = value

    @property
    def daemon(self) -> bool:
        return self._daemon

    @daemon.setter
    def daemon(self, value: bool) -> None:
        if self._is_started():
            raise RuntimeError("cannot set daemon status of active thread")
        self._daemon = value

    @property
    def ident(self) -> int | None:
        """The OS thread identifier, or `None` if not yet started."""
        raw: int = __emit_cpp__[int]("static_cast<int64_t>(this->_h.ident.load())")
        if raw == 0:
            return None
        return raw

    @property
    def native_id(self) -> int | None:
        """A best-effort native thread id (same value as `ident` here), or
        `None` if not yet started.
        """
        raw: int = __emit_cpp__[int]("this->_h.native.load()")
        if raw == 0:
            return None
        return raw


# --- module-level helpers --------------------------------------------

@__noexcept__
def get_ident() -> int:
    """Return the calling thread's identifier -- a non-zero integer,
    unique among currently-alive threads (may be recycled after a thread
    exits), matching CPython's `threading.get_ident()`.
    """
    return __emit_cpp__[int]("static_cast<int64_t>(NatPy::rt::natpy_rt_thread_ident())")


@__noexcept__
def active_count() -> int:
    """Return the number of `Thread` objects currently alive: started,
    `run()` not yet returned, plus 1 for the main thread.
    """
    return __emit_cpp__[int]("NatPy::rt::natpy_rt_thread_active_counter().load() + 1")
