"""concurrent.futures -- a thread pool and the futures its tasks complete.

`ThreadPoolExecutor` runs callables on a pool of native threads
(docs/03-semantics/concurrency.md §6): `submit(fn)` returns a `Future`, `map(fn, items)`
returns their results in order. Workers are real `std::thread`s with no GIL, so CPU-bound
work scales across cores.

**Deviations from CPython:**

- `submit` takes a zero-argument callable: bind arguments with a lambda or
  `functools.partial` (`ex.submit(lambda: work(x, y))`), as for `threading.Thread`.
- `map` takes a single iterable; `zip` several first. `chunksize` is accepted and ignored,
  as CPython's thread pool ignores it.
- `Future.cancel()`/`add_done_callback()`, `shutdown(cancel_futures=...)` and
  `ProcessPoolExecutor` are not provided.
- A `-> None` function's results are `None` values of `builtins._NoneType`
  (generics.md §7a): `ex.map(update_row, rows)` is an `Iterator` of `None`s, as in CPython.
"""
from __future__ import annotations

from typing import Callable, Final, Iterable, Iterator

from natpy import __cpp_include__, __emit_cpp__, __noexcept__


__cpp_include__("<natpy_rt/threading.h>", cpp_only=False)


FIRST_COMPLETED: Final[str] = "FIRST_COMPLETED"
FIRST_EXCEPTION: Final[str] = "FIRST_EXCEPTION"
ALL_COMPLETED: Final[str] = "ALL_COMPLETED"


@__noexcept__
def _monotonic() -> float:
    return __emit_cpp__[float]("NatPy::rt::natpy_rt_monotonic()")


class _Waiter:
    """A completion counter several futures bump, for `wait` and `as_completed`."""

    __emit_cpp__("""
    public:
        std::shared_ptr<NatPy::rt::NatpyFutureWaiter> _w = std::make_shared<NatPy::rt::NatpyFutureWaiter>();
    """)

    def watch[R](self, future: Future[R]) -> None:
        __emit_cpp__("NatPy::rt::natpy_rt_future_add_waiter(future->_s, this->_w);")

    def unwatch[R](self, future: Future[R]) -> None:
        __emit_cpp__("NatPy::rt::natpy_rt_future_remove_waiter(future->_s, this->_w);")

    def wait(self, seen: int, deadline: float | None) -> int:
        """Block until a completion past `seen` or the deadline; returns the completion count."""
        if deadline is None:
            return __emit_cpp__[int]("NatPy::rt::natpy_rt_waiter_wait(*this->_w, seen, false, 0.0)")
        limit: float = deadline
        return __emit_cpp__[int]("NatPy::rt::natpy_rt_waiter_wait(*this->_w, seen, true, limit)")


class Future[R]:
    """The eventual result of a callable run by an executor.

    The worker stores the return value, or the exception the callable raised, and marks the
    future done; `result()` returns the value or re-raises that exception with its own class.
    """

    __emit_cpp__("public: NatPy::rt::NatpyFutureState _s;")

    _value: list[R]

    def __init__(self) -> None:
        self._value = []

    def _run(self, fn: Callable[[], R]) -> None:
        # A foreign C++ exception is translated once, here, so result() and exception() see one object.
        __emit_cpp__("""
        NatPy::rt::natpy_rt_future_run(this->_s, [&] {
            try {
                this->_value->append(fn());
            } catch (...) {
                NatPy::rt::natpy_throw_carrier(NatPy::rt::natpy_translate_foreign());
            }
        });
        """)

    def _wait_done(self, timeout: float | None) -> None:
        if timeout is None:
            __emit_cpp__("NatPy::rt::natpy_rt_future_wait(this->_s, false, 0.0);")
            return
        limit: float = timeout
        if not __emit_cpp__[bool]("NatPy::rt::natpy_rt_future_wait(this->_s, true, limit)"):
            raise TimeoutError()

    def _failed(self) -> bool:
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_future_failed(this->_s)")

    def done(self) -> bool:
        """Return `True` once the callable has returned or raised."""
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_future_done(this->_s)")

    def running(self) -> bool:
        """Return `True` while a worker is executing the callable."""
        return __emit_cpp__[bool]("NatPy::rt::natpy_rt_future_running(this->_s)")

    def cancelled(self) -> bool:
        """Always `False`: NatPy futures cannot be cancelled."""
        return False

    def result(self, timeout: float | None = None) -> R:
        """Wait at most `timeout` seconds (forever by default) and return the callable's
        value, re-raising its exception; `TimeoutError` if it is still running.
        """
        self._wait_done(timeout)
        __emit_cpp__("NatPy::rt::natpy_rt_future_rethrow(this->_s);")
        return self._value[0]

    def exception(self, timeout: float | None = None) -> Exception | None:
        """Wait like `result()` and return the exception the callable raised, or `None`."""
        self._wait_done(timeout)
        if not self._failed():
            return None
        return __emit_cpp__[Exception | None]("""[&]() -> NatPy::rt::NullableRef<NatPy::rt::Exception> {
            NatPy::rt::NullableRef<NatPy::rt::Exception> raised;
            try {
                NatPy::rt::natpy_rt_future_rethrow(this->_s);
            } catch (...) {
                raised = NatPy::rt::natpy_translate_foreign();
            }
            return raised;
        }()""")


def _result_iterator[R](fs: list[Future[R]], deadline: float | None) -> Iterator[R]:
    for f in fs:
        if deadline is None:
            yield f.result()
        else:
            yield f.result(deadline - _monotonic())


def _bind_call[T, R](fn: Callable[[T], R], item: T) -> Callable[[], R]:
    """`fn(item)` as a call of no arguments, with `item` fixed now."""
    return lambda: fn(item)


class ThreadPoolExecutor:
    """Runs submitted callables on up to `max_workers` native threads.

    Workers start on demand. `shutdown()` (or leaving a `with` block) stops new submissions,
    lets the queued tasks finish and, with `wait=True`, waits for the workers. Dropping the
    executor without `shutdown()` stops it without waiting; process exit waits for every pool.
    """

    __emit_cpp__("protected: NatPy::rt::NatpyWorkPool _pool;\n\npublic:")

    _max_workers: int

    def __init__(self, max_workers: int | None = None, thread_name_prefix: str = "") -> None:
        if max_workers is None:
            cores: int = __emit_cpp__[int]("static_cast<int64_t>(std::thread::hardware_concurrency())")
            self._max_workers = min(32, max(cores, 1) + 4)
        else:
            if max_workers <= 0:
                raise ValueError("max_workers must be greater than 0")
            self._max_workers = max_workers
        __emit_cpp__("this->_pool.set_max_workers(this->_max_workers);")

    def _schedule(self, task: Callable[[], None]) -> None:
        if not __emit_cpp__[bool]("this->_pool.submit(task)"):
            if __emit_cpp__[bool]("NatPy::rt::natpy_rt_process_executors_closed()"):
                raise RuntimeError("cannot schedule new futures after interpreter shutdown")
            raise RuntimeError("cannot schedule new futures after shutdown")

    def submit[R](self, fn: Callable[[], R]) -> Future[R]:
        """Schedule `fn()` on a worker and return its `Future`."""
        future: Future[R] = Future[R]()

        def task() -> None:
            future._run(fn)

        self._schedule(task)
        return future

    def map[T, R](self, fn: Callable[[T], R], items: Iterable[T], timeout: float | None = None,
                  chunksize: int = 1) -> Iterator[R]:
        """Schedule `fn(item)` for every item now and return an iterator over the results in
        item order. Iterating re-raises an item's exception when it is reached, and raises
        `TimeoutError` if a result is not ready `timeout` seconds after this call.
        """
        deadline: float | None = None
        if timeout is not None:
            deadline = _monotonic() + timeout
        fs: list[Future[R]] = []
        for item in items:
            # Bound through a helper: a lambda written here would capture the loop variable (control-flow.md §2).
            fs.append(self.submit(_bind_call(fn, item)))
        return _result_iterator(fs, deadline)

    def shutdown(self, wait: bool = True) -> None:
        """Stop accepting work; queued tasks still run. With `wait`, return once all finished."""
        __emit_cpp__("this->_pool.shutdown(wait);")

    def __enter__(self) -> ThreadPoolExecutor:
        return self

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.shutdown(True)


def wait[R](fs: Iterable[Future[R]], timeout: float | None = None,
            return_when: str = ALL_COMPLETED) -> tuple[set[Future[R]], set[Future[R]]]:
    """Wait until the futures complete as `return_when` asks (`ALL_COMPLETED`,
    `FIRST_COMPLETED` or `FIRST_EXCEPTION`) or the timeout elapses; returns `(done, not_done)`.
    """
    pending: list[Future[R]] = list(fs)
    waiter = _Waiter()
    for f in pending:
        waiter.watch(f)
    deadline: float | None = None
    if timeout is not None:
        deadline = _monotonic() + timeout
    seen: int = 0
    done: set[Future[R]] = set()
    not_done: set[Future[R]] = set()
    while True:
        done = set()
        not_done = set()
        failed = False
        for f in pending:
            if f.done():
                done.add(f)
                if f._failed():
                    failed = True
            else:
                not_done.add(f)
        if not not_done:
            break
        if return_when == FIRST_COMPLETED and len(done) > 0:
            break
        if return_when == FIRST_EXCEPTION and failed:
            break
        if deadline is not None and _monotonic() >= deadline:
            break
        seen = waiter.wait(seen, deadline)
    for f in pending:
        waiter.unwatch(f)
    return (done, not_done)


def as_completed[R](fs: Iterable[Future[R]], timeout: float | None = None) -> Iterator[Future[R]]:
    """Yield the futures as they complete (finished ones first); raises `TimeoutError` if some
    are still running `timeout` seconds after the call.
    """
    pending: list[Future[R]] = list(fs)
    total: int = len(pending)
    waiter = _Waiter()
    for f in pending:
        waiter.watch(f)
    deadline: float | None = None
    if timeout is not None:
        deadline = _monotonic() + timeout
    seen: int = 0
    while len(pending) > 0:
        still: list[Future[R]] = []
        for f in pending:
            if f.done():
                yield f
            else:
                still.append(f)
        pending = still
        if len(pending) == 0:
            break
        if deadline is not None and _monotonic() >= deadline:
            raise TimeoutError(str(len(pending)) + " (of " + str(total) + ") futures unfinished")
        seen = waiter.wait(seen, deadline)
