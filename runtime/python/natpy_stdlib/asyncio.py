"""asyncio -- the event loop, tasks and what synchronizes them (docs/03-semantics/async.md §9).

One loop runs its tasks on one thread, in CPython's order: a turn runs what was ready when it began, first come first
served, and a wait on a timer or on another thread happens only when nothing is ready.

**Deviations from CPython:**

- Callables given to the loop take no arguments: bind them with a lambda or `functools.partial`, as for
  `threading.Thread` (`call_soon`, `call_later`, `call_at`, `call_soon_threadsafe`, `run_in_executor`, `to_thread`).
- `current_task()` and `all_tasks()` give tasks as `_AnyFuture`, the base of `Future[T]` and `Task[T]` without what depends
  on the result.
- `gather` of awaitables of different types gives a tuple, and with `return_exceptions=True` a `list[object]`.
- The loop holds its tasks until they end, where CPython may collect one that nobody refers to.
- There are no streams, subprocesses, signals, transports, `contextvars`, debug mode, policies or eager tasks.
"""
from __future__ import annotations

import sys
import time as _time
from abc import abstractmethod
from builtins import TimeoutError
from concurrent.futures import ThreadPoolExecutor
from threading import Condition as _ThreadCondition
from typing import Any, AsyncIterator, Awaitable, Callable, Coroutine, Final, Iterable, Iterator, Sequence

from _async import CancelledError, _Closing, _Coroutine, _Hooks, _set_hooks

from natpy import __cpp_include__, __emit_cpp__

__cpp_include__("<natpy_rt/async.h>", cpp_only=False)

FIRST_COMPLETED: Final[str] = "FIRST_COMPLETED"
FIRST_EXCEPTION: Final[str] = "FIRST_EXCEPTION"
ALL_COMPLETED: Final[str] = "ALL_COMPLETED"

_PENDING: Final[int] = 0
_CANCELLED: Final[int] = 1
_FINISHED: Final[int] = 2


class InvalidStateError(Exception):
    """The operation is not allowed in this state."""


class QueueEmpty(Exception):
    """Raised by `Queue.get_nowait()` of an empty queue."""


class QueueFull(Exception):
    """Raised by `Queue.put_nowait()` of a full queue."""


class QueueShutDown(Exception):
    """Raised when putting on, or getting from, a queue that was shut down."""


class _Ready:
    """Something the loop runs once."""

    @abstractmethod
    def _run(self) -> None: ...


class Handle(_Ready):
    """A callback given to the loop; `cancel()` keeps it from running."""

    _callback: Callable[[], None] | None
    _loop: AbstractEventLoop

    def __init__(self, callback: Callable[[], None], loop: AbstractEventLoop) -> None:
        self._callback = callback
        self._loop = loop

    def cancel(self) -> None:
        self._callback = None

    def cancelled(self) -> bool:
        return self._callback is None

    def _run(self) -> None:
        callback = self._callback
        if callback is None:
            return
        try:
            callback()
        except SystemExit:
            raise
        except BaseException as exc:
            self._loop._report("Exception in callback", exc)


class TimerHandle(Handle):
    """A callback the loop runs at a time of its clock."""

    _when: float
    _scheduled: bool

    def __init__(self, when: float, callback: Callable[[], None], loop: AbstractEventLoop) -> None:
        super().__init__(callback, loop)
        self._when = when
        self._scheduled = True

    def when(self) -> float:
        return self._when

    def cancel(self) -> None:
        if not self.cancelled():
            super().cancel()
            if self._scheduled:
                self._loop._timer_cancelled()


def _heap_up(heap: list[TimerHandle], first: int, at: int) -> None:
    """Move the entry at `at` towards the root, which is at `first`, past every later one."""
    item = heap[at]
    while at > first:
        above = (at - 1) >> 1
        if not item._when < heap[above]._when:
            break
        heap[at] = heap[above]
        at = above
    heap[at] = item


def _heap_settle(heap: list[TimerHandle], first: int) -> None:
    """Restore the heap under `first`: its entry goes down to a leaf along the earlier children, then up again."""
    end = len(heap)
    item = heap[first]
    at = first
    child = 2 * at + 1
    while child < end:
        if child + 1 < end and not heap[child]._when < heap[child + 1]._when:
            child += 1
        heap[at] = heap[child]
        at = child
        child = 2 * at + 1
    heap[at] = item
    _heap_up(heap, first, at)


def _heap_pop(heap: list[TimerHandle]) -> TimerHandle:
    last = heap.pop()
    if len(heap) == 0:
        return last
    earliest = heap[0]
    heap[0] = last
    _heap_settle(heap, 0)
    return earliest


_NEVER: Final[float] = float("inf")


def _cannot_wait() -> bool:
    return __emit_cpp__[bool]("NatPy::rt::kNatpyOnBrowserPage")


def _schedule_on_page(delay: float, tick: Callable[[], None]) -> None:
    __emit_cpp__("NatPy::rt::natpy_call_on_page(delay, tick);")


class AbstractEventLoop:
    """The event loop of a thread: `asyncio.new_event_loop()` makes one."""

    _ready: list[_Ready]
    _spare: list[_Ready]
    _timers: list[TimerHandle]
    _timers_cancelled: int
    _mail: list[_Ready]
    _mailbox: _ThreadCondition
    _tasks: list[_AnyFuture]
    _generators: list[_Closing]
    _failed: list[_AnyFuture]
    _executor: ThreadPoolExecutor | None
    _handler: Callable[[AbstractEventLoop, str, Exception | None], None] | None
    _stopping: bool
    _running: bool
    _closed: bool
    _names: int
    _schedule: Callable[[float, Callable[[], None]], None] | None  # of a loop that a host drives (`run_hosted`)
    _tick_at: float  # when the host calls next, by the loop's clock; infinity: it does not
    _tick: int       # the number of that call: an older one does nothing

    __emit_cpp__("""
    public:
        std::atomic<bool> _has_mail{false};
        _AnyFuture* _current = nullptr;  // the task that runs, which `_turn` holds
    """)

    def __init__(self) -> None:
        self._ready = []
        self._spare = []
        self._timers = []
        self._timers_cancelled = 0
        self._mail = []
        self._mailbox = _ThreadCondition()
        self._tasks = []
        self._generators = []
        self._failed = []
        self._executor = None
        self._handler = None
        self._stopping = False
        self._running = False
        self._closed = False
        self._names = 0
        self._schedule = None
        self._tick_at = _NEVER
        self._tick = 0

    # ---- callbacks ----

    def time(self) -> float:
        """The loop's clock, `time.monotonic()`."""
        return _time.monotonic()

    def call_soon(self, callback: Callable[[], None]) -> Handle:
        """Run `callback()` in the next turn."""
        self._check_closed()
        handle = Handle(callback, self)
        self._ready.append(handle)
        return handle

    def call_later(self, delay: float, callback: Callable[[], None]) -> TimerHandle:
        """Run `callback()` in `delay` seconds."""
        return self.call_at(self.time() + delay, callback)

    def call_at(self, when: float, callback: Callable[[], None]) -> TimerHandle:
        """Run `callback()` when the loop's clock reaches `when`."""
        self._check_closed()
        timer = TimerHandle(when, callback, self)
        self._timers.append(timer)
        _heap_up(self._timers, 0, len(self._timers) - 1)
        return timer

    def call_soon_threadsafe(self, callback: Callable[[], None]) -> Handle:
        """`call_soon` from any thread; the loop wakes up if it waits."""
        handle = Handle(callback, self)
        self._post(handle)
        return handle

    def _post(self, item: _Ready) -> None:
        with self._mailbox:
            self._check_closed()
            self._mail.append(item)
            __emit_cpp__("this->_has_mail.store(true, std::memory_order_release);")
            self._mailbox.notify()
            if self._schedule is not None:
                self._ask_for_tick(self.time())

    def _timer_cancelled(self) -> None:
        self._timers_cancelled += 1

    # ---- running ----

    def _check_closed(self) -> None:
        if self._closed:
            raise RuntimeError("Event loop is closed")

    def _take_mail(self, timeout: float | None) -> None:
        """What other threads posted, after waiting at most `timeout` seconds for some."""
        with self._mailbox:
            if len(self._mail) == 0 and timeout != 0.0:
                self._mailbox.wait(timeout)
            self._ready.extend(self._mail)
            self._mail.clear()
            __emit_cpp__("this->_has_mail.store(false, std::memory_order_relaxed);")

    def _drop_cancelled_timers(self) -> None:
        if self._timers_cancelled > 50 and self._timers_cancelled * 2 > len(self._timers):
            kept: list[TimerHandle] = []
            for timer in self._timers:
                if timer.cancelled():
                    timer._scheduled = False
                else:
                    kept.append(timer)
            self._timers = kept
            self._timers_cancelled = 0
            for at in range(len(kept) // 2 - 1, -1, -1):
                _heap_settle(kept, at)
        while len(self._timers) > 0 and self._timers[0].cancelled():
            _heap_pop(self._timers)._scheduled = False
            self._timers_cancelled -= 1

    def _turn(self, wait: bool) -> None:
        """One turn: run what is ready, after waiting for the next timer or another thread if nothing is."""
        timeout: float | None = None
        if len(self._timers) > 0:
            self._drop_cancelled_timers()
        if not wait or len(self._ready) > 0 or self._stopping:
            timeout = 0.0
        elif len(self._timers) > 0:
            timeout = max(0.0, self._timers[0]._when - self.time())
        if timeout != 0.0 and _cannot_wait():
            raise RuntimeError("the only thread of a browser page cannot wait: start the loop with loop.run_hosted()")
        if timeout != 0.0 or __emit_cpp__[bool]("this->_has_mail.load(std::memory_order_acquire)"):
            self._take_mail(timeout)
        if len(self._timers) > 0:
            now = self.time() + 1e-9
            while len(self._timers) > 0 and self._timers[0]._when < now:
                timer = _heap_pop(self._timers)
                timer._scheduled = False
                if timer.cancelled():
                    self._timers_cancelled -= 1
                self._ready.append(timer)
        batch = self._ready
        self._ready = self._spare
        self._spare = batch
        ran = 0
        try:
            for item in batch:
                ran += 1
                item._run()
        finally:
            if ran < len(batch):
                self._ready[0:0] = batch[ran:]
            batch.clear()

    def run_forever(self) -> None:
        """Run until `stop()` is called."""
        self._check_closed()
        if self._running:
            raise RuntimeError("This event loop is already running")
        if _running_loop() is not None:
            raise RuntimeError("Cannot run the event loop while another loop is running")
        self._running = True
        _set_running_loop(self)
        try:
            while True:
                self._turn(True)
                if self._stopping:
                    break
        finally:
            self._stopping = False
            self._running = False
            _set_running_loop(None)

    def run_hosted(self, schedule: Callable[[float, Callable[[], None]], None] | None = None) -> None:
        """Return at once, and let the event loop of a host -- a browser page, a user interface -- run this one.

        `schedule(delay, tick)` asks the host to call `tick()` once in `delay` seconds, on the thread of this call; it may
        itself be called from any thread. Without one the loop runs on the page a browser shows. What reaches the loop from
        outside its own callbacks does so through `call_soon_threadsafe`. CPython has no such method.
        """
        self._check_closed()
        if self._running:
            raise RuntimeError("This event loop is already running")
        if self._schedule is not None:
            raise RuntimeError("This event loop already runs on a host")
        if schedule is None:
            if not _cannot_wait():
                raise RuntimeError("run_hosted() needs a 'schedule' outside a browser")
            __emit_cpp__("NatPy::rt::natpy_rt_process_init(0, nullptr);")  # the page outlives `__main__`
            self._schedule = _schedule_on_page
        else:
            self._schedule = schedule
        with self._mailbox:
            self._ask_for_tick(self.time())

    def _ask_for_tick(self, when: float) -> None:
        """Have the host call at `when`, unless it calls sooner. The mailbox is locked."""
        schedule = self._schedule
        if schedule is None or when >= self._tick_at:
            return
        self._tick_at = when
        self._tick += 1
        number = self._tick
        schedule(max(0.0, when - self.time()), lambda: self._run_tick(number))

    def _run_tick(self, number: int) -> None:
        with self._mailbox:
            if number != self._tick or self._closed:
                return
            self._tick_at = -1.0  # what is posted during the turn needs no other call
        self._stopping = True
        try:
            self.run_forever()
        finally:
            with self._mailbox:
                self._tick_at = _NEVER
                if not self._closed:
                    if len(self._ready) > 0 or len(self._mail) > 0:
                        self._ask_for_tick(self.time())
                    elif len(self._timers) > 0:
                        self._ask_for_tick(self._timers[0]._when)

    def run_until_complete[T](self, future: Awaitable[T]) -> T:
        """Run until `future` is done and return its result."""
        self._check_closed()
        if self._running:
            raise RuntimeError("This event loop is already running")
        if _running_loop() is not None:
            raise RuntimeError("Cannot run the event loop while another loop is running")
        fut = _ensure_future(future, self)
        stopper = _Stopper(self)
        fut._add_waiter(stopper)
        try:
            self.run_forever()
        finally:
            fut._remove_waiter(stopper)
        if not fut.done():
            raise RuntimeError("Event loop stopped before Future completed.")
        return fut.result()

    def stop(self) -> None:
        """End `run_forever` after this turn."""
        self._stopping = True

    def is_running(self) -> bool:
        return self._running

    def is_closed(self) -> bool:
        return self._closed

    def close(self) -> None:
        """Drop what the loop holds. Tasks that did not end never will."""
        if self._running:
            raise RuntimeError("Cannot close a running event loop")
        if self._closed:
            return
        with self._mailbox:
            self._closed = True
            self._mail.clear()
        self._ready.clear()
        self._timers.clear()
        pending = self._tasks
        self._tasks = []
        for task in pending:
            task._drop()
        for failed in self._failed:
            if failed._unseen:
                self._report("Task exception was never retrieved", failed._exception)
        self._failed.clear()
        executor = self._executor
        self._executor = None
        if executor is not None:
            executor.shutdown(False)

    async def shutdown_asyncgens(self) -> None:
        """Close the async generators that have a `finally` still to run."""
        closing = self._generators
        self._generators = []
        for generator in closing:
            if generator._close_needed():
                await generator.aclose()

    async def shutdown_default_executor(self) -> None:
        """Wait for the threads of `to_thread` and `run_in_executor(None, ...)`."""
        executor = self._executor
        if executor is None:
            return
        self._executor = None
        helper = ThreadPoolExecutor(max_workers=1)
        pool: ThreadPoolExecutor = executor
        await self.run_in_executor(helper, lambda: pool.shutdown(True))
        helper.shutdown(False)

    # ---- futures and tasks ----

    def create_future[T](self) -> Future[T]:
        return Future[T](self)

    def create_task[T](self, coro: Coroutine[Any, Any, T], *, name: str | None = None) -> Task[T]:
        """Schedule `coro` to run."""
        self._check_closed()
        return Task[T](coro, self, name)

    def run_in_executor[T](self, executor: ThreadPoolExecutor | None, func: Callable[[], T]) -> Future[T]:
        """Run `func()` on a thread of `executor`, or of the loop's own pool."""
        self._check_closed()
        pool = executor
        if pool is None:
            pool = self._executor
            if pool is None:
                pool = ThreadPoolExecutor(thread_name_prefix="asyncio")
                self._executor = pool
        call = _ThreadCall[T](func, Future[T](self))
        pool._schedule(call._work)
        return call._future

    def _adopt(self, task: _AnyFuture) -> None:
        task._place = len(self._tasks)
        self._tasks.append(task)

    def _release(self, task: _AnyFuture) -> None:
        at = task._place
        if at < 0:
            return
        last = self._tasks.pop()
        if at < len(self._tasks):
            self._tasks[at] = last
            last._place = at
        task._place = -1

    def _keep_failed(self, future: _AnyFuture) -> None:
        if len(self._failed) >= 64:
            self._failed = [f for f in self._failed if f._unseen]
        self._failed.append(future)

    # ---- errors ----

    def set_exception_handler(self, handler: Callable[[AbstractEventLoop, str, Exception | None], None] | None) -> None:
        """Call `handler(loop, message, exception)` for errors that nobody else receives."""
        self._handler = handler

    def _report(self, message: str, exc: Exception | None) -> None:
        handler = self._handler
        if handler is not None:
            handler(self, message, exc)
            return
        text = message if exc is None else f"{message}\n{type(exc).__name__}: {exc}"
        sys.stderr.write(text + "\n")


class _Stopper(_Ready):
    _loop: AbstractEventLoop

    def __init__(self, loop: AbstractEventLoop) -> None:
        self._loop = loop

    def _run(self) -> None:
        self._loop.stop()


def _running_loop() -> AbstractEventLoop | None:
    if __emit_cpp__[bool]("NatPy::rt::natpy_async_loop() == nullptr"):
        return None
    return __emit_cpp__[AbstractEventLoop](
        "NatPy::rt::natpy_self_ref(static_cast<AbstractEventLoop*>(NatPy::rt::natpy_async_loop()))")


def _set_running_loop(loop: AbstractEventLoop | None) -> None:
    __emit_cpp__("NatPy::rt::natpy_async_loop() = loop.operator->();")


def get_running_loop() -> AbstractEventLoop:
    """The loop that runs this code; RuntimeError outside one."""
    loop = _running_loop()
    if loop is None:
        raise RuntimeError("no running event loop")
    return loop


def get_event_loop() -> AbstractEventLoop:
    """The same: a thread has no loop but the one that runs."""
    return get_running_loop()


def new_event_loop() -> AbstractEventLoop:
    return AbstractEventLoop()


class _GeneratorHooks(_Hooks):
    def _adopt(self, generator: _Closing) -> None:
        loop = _running_loop()
        if loop is not None:
            generator._move(len(loop._generators))
            loop._generators.append(generator)

    def _release(self, generator: _Closing) -> None:
        at = generator._move(-1)
        loop = _running_loop()
        if loop is None or at >= len(loop._generators) or loop._generators[at] is not generator:
            return  # it ends in another loop than it began in, or the loop is closing them all
        last = loop._generators.pop()
        if at < len(loop._generators):
            loop._generators[at] = last
            last._move(at)

    def _close(self, generator: _Closing) -> None:
        loop = _running_loop()
        if loop is not None:
            loop._ready.append(_CloseGenerator(generator, loop))


class _CloseGenerator(_Ready):
    _generator: _Closing
    _loop: AbstractEventLoop

    def __init__(self, generator: _Closing, loop: AbstractEventLoop) -> None:
        self._generator = generator
        self._loop = loop

    def _run(self) -> None:
        self._loop.create_task(self._generator.aclose())


def _hook_generators() -> bool:
    _set_hooks(_GeneratorHooks())
    return True


_HOOKED: bool = _hook_generators()


class _AnyFuture:
    """What a `Future[T]` or `Task[T]` has whatever its result."""

    _loop: AbstractEventLoop
    _state: int
    _exception: Exception | None
    _cancel_message: str | None
    _first: _Ready | None
    _rest: list[_Ready] | None
    _unseen: bool
    _place: int

    def __init__(self, loop: AbstractEventLoop) -> None:
        self._loop = loop
        self._state = _PENDING
        self._exception = None
        self._cancel_message = None
        self._first = None
        self._rest = None
        self._unseen = False
        self._place = -1

    def get_loop(self) -> AbstractEventLoop:
        return self._loop

    def done(self) -> bool:
        """Whether it has a result or an exception, or was cancelled."""
        return self._state != _PENDING

    def cancelled(self) -> bool:
        return self._state == _CANCELLED

    def cancel(self, msg: str | None = None) -> bool:
        """Cancel it; `False` if it is done."""
        return self._cancel(msg)

    def _cancel(self, msg: str | None) -> bool:
        if self._state != _PENDING:
            return False
        self._cancel_message = msg
        self._end(_CANCELLED)
        return True

    def cancelling(self) -> int:
        """The cancellations asked of a task and not taken back."""
        return 0

    def uncancel(self) -> int:
        return 0

    def get_name(self) -> str:
        return ""

    def _cancelled_error(self) -> Exception:
        exc = self._exception
        if exc is not None:
            self._exception = None
            return exc
        message = self._cancel_message
        return CancelledError() if message is None else CancelledError(message)

    def exception(self) -> Exception | None:
        """Its exception, or `None`; raises `CancelledError` if it was cancelled."""
        if self._state == _CANCELLED:
            raise self._cancelled_error()
        if self._state == _PENDING:
            raise InvalidStateError("Exception is not set.")
        self._unseen = False
        return self._exception

    def set_exception(self, exception: Exception) -> None:
        if self._state != _PENDING:
            raise InvalidStateError("invalid state")
        self._exception = exception
        self._unseen = True
        self._loop._keep_failed(self)
        self._end(_FINISHED)

    def _check_result(self) -> None:
        """Raise unless there is a result."""
        if self._state == _CANCELLED:
            raise self._cancelled_error()
        if self._state == _PENDING:
            raise InvalidStateError("Result is not set.")
        exc = self._exception
        if exc is not None:
            self._unseen = False
            raise exc

    def _end(self, state: int) -> None:
        """It is done: the loop runs what waits for it."""
        self._state = state
        first = self._first
        if first is not None:
            self._first = None
            self._loop._ready.append(first)
        rest = self._rest
        if rest is not None:
            self._rest = None
            self._loop._ready.extend(rest)

    def _add_waiter(self, item: _Ready) -> None:
        """Have the loop run `item` once it is done."""
        if self._state != _PENDING:
            self._loop._ready.append(item)
        elif self._first is None and self._rest is None:
            self._first = item
        else:
            rest = self._rest
            if rest is None:
                self._rest = [item]
            else:
                rest.append(item)

    def _remove_waiter(self, item: _Ready) -> None:
        if self._first is item:
            self._first = None
        rest = self._rest
        if rest is not None:
            self._rest = [r for r in rest if r is not item]

    def _has_failed(self) -> bool:
        return self._state == _FINISHED and self._exception is not None

    def _outcome(self) -> object | None:
        """Its result, or the exception instead."""
        if self._state == _CANCELLED:
            return self._cancelled_error()
        self._unseen = False
        return self._exception

    def _drop(self) -> None:
        """The loop closes and it never ended."""


class Future[T](_AnyFuture, Awaitable[T]):
    """The result of something that ends later."""

    __emit_cpp__("public: std::optional<T> _value;")

    def __init__(self, loop: AbstractEventLoop | None = None) -> None:
        super().__init__(get_running_loop() if loop is None else loop)

    def result(self) -> T:
        """Its result, or raise its exception."""
        self._check_result()
        return __emit_cpp__[T]("*this->_value")

    def set_result(self, result: T) -> None:
        if self._state != _PENDING:
            raise InvalidStateError("invalid state")
        self._store(result)

    def _store(self, result: T) -> None:
        __emit_cpp__("this->_value.emplace(std::move(result));")
        self._end(_FINISHED)

    async def __await__(self) -> T:
        if self._state == _PENDING:
            __emit_cpp__("co_await NatPy::rt::AsyncWait{static_cast<_AnyFuture*>(this)};")
        return self.result()

    def _outcome(self) -> object | None:
        if self._state == _FINISHED and self._exception is None:
            return __emit_cpp__[object | None]("NatPy::rt::natpy_as_object(*this->_value)")
        return super()._outcome()

    def add_done_callback(self, fn: Callable[[Future[T]], None]) -> None:
        """Have the loop call `fn(future)` once it is done."""
        self._add_waiter(_DoneCallback[T](self, fn))

    def remove_done_callback(self, fn: Callable[[Future[T]], None]) -> int:
        """Remove every `fn` added; how many there were."""
        removed = 0
        kept: list[_Ready] = []
        first = self._first
        if first is not None:
            kept.append(first)
        rest = self._rest
        if rest is not None:
            kept.extend(rest)
        self._first = None
        self._rest = None
        for item in kept:
            if isinstance(item, _DoneCallback[T]) and item._callback == fn:
                removed += 1
            else:
                self._add_waiter(item)
        return removed


class _DoneCallback[T](_Ready):
    _future: Future[T]
    _callback: Callable[[Future[T]], None]

    def __init__(self, future: Future[T], callback: Callable[[Future[T]], None]) -> None:
        self._future = future
        self._callback = callback

    def _run(self) -> None:
        try:
            self._callback(self._future)
        except SystemExit:
            raise
        except BaseException as exc:
            self._future._loop._report("Exception in callback", exc)


class _ThreadCall[T](_Ready):
    """A call that runs on another thread, and the future that gets what it gives."""

    _func: Callable[[], T]
    _future: Future[T]
    _raised: Exception | None

    __emit_cpp__("public: std::optional<T> _value;")

    def __init__(self, func: Callable[[], T], future: Future[T]) -> None:
        self._func = func
        self._future = future
        self._raised = None

    def _work(self) -> None:
        try:
            __emit_cpp__("this->_value.emplace(this->_func());")
        except BaseException as exc:
            self._raised = exc
        try:
            self._future._loop._post(self)
        except RuntimeError:
            pass  # the loop closed meanwhile

    def _run(self) -> None:
        if self._future.done():
            return
        raised = self._raised
        if raised is not None:
            self._future.set_exception(raised)
        else:
            self._future._store(__emit_cpp__[T]("*std::move(this->_value)"))


class Task[T](Future[T], _Ready):
    """A coroutine that the loop runs: `asyncio.create_task(coro)`."""

    __emit_cpp__("""
    public:
        NatPy::rt::CoroutineImpl<T> _coro;
        NatPy::rt::AsyncRun _at;

        // Plain pointers: whoever runs the loop holds it, and its `_turn` holds the task.
        void _step(NatPy::rt::NullableRef<NatPy::rt::Exception>* thrown) {
            AbstractEventLoop* const loop = this->_loop.get();
            _AnyFuture* const previous = std::exchange(loop->_current, this);
            NatPy::rt::AsyncStep step;
            const bool finished = this->_at.step(step, thrown);
            loop->_current = previous;
            if (finished) {
                this->_finish();
            } else if (step.waits_for == nullptr) {
                loop->_ready->append(NatPy::rt::natpy_self_ref(this));
            } else {
                this->_wait_for(NatPy::rt::natpy_self_ref(static_cast<_AnyFuture*>(step.waits_for)));
            }
        }
    """)

    _name: str | None
    _waits_for: _AnyFuture | None
    _must_cancel: bool
    _cancels: int
    _started: bool

    def __init__(self, coro: Coroutine[Any, Any, T], loop: AbstractEventLoop | None = None, name: str | None = None) -> None:
        super().__init__(loop)
        self._name = name
        self._waits_for = None
        self._must_cancel = False
        self._cancels = 0
        self._started = False
        self._loop._names += 1
        if name is None:
            __emit_cpp__("this->_number = this->_loop->_names;")
        own: _Coroutine[T] = coro if isinstance(coro, _Coroutine[T]) else _delegate(coro)
        __emit_cpp__("""
        this->_coro = own->_natpy_take();
        this->_at.at = &this->_coro.promise();
        """)
        self._loop._adopt(self)
        self._loop._ready.append(self)

    __emit_cpp__("public: int64_t _number = 0;")

    def get_name(self) -> str:
        name = self._name
        if name is not None:
            return name
        number: int = __emit_cpp__[int]("this->_number")
        return f"Task-{number}"

    def set_name(self, value: str) -> None:
        self._name = value

    def set_result(self, result: T) -> None:
        raise RuntimeError("Task does not support set_result operation")

    def set_exception(self, exception: Exception) -> None:
        raise RuntimeError("Task does not support set_exception operation")

    def cancel(self, msg: str | None = None) -> bool:
        """Ask the task to stop: `CancelledError` is raised where it waits. `False` if it is done."""
        if self._state != _PENDING:
            return False
        self._cancels += 1
        waits_for = self._waits_for
        if waits_for is not None and waits_for.cancel(msg):
            return True
        self._must_cancel = True
        self._cancel_message = msg
        return True

    def cancelling(self) -> int:
        return self._cancels

    def uncancel(self) -> int:
        """Take one `cancel()` back; how many are left."""
        if self._cancels > 0:
            self._cancels -= 1
            if self._cancels == 0:
                self._must_cancel = False
        return self._cancels

    def _run(self) -> None:
        """One step: run the coroutine until it waits or ends."""
        if self._state != _PENDING:
            return
        if self._waits_for is not None:
            self._waits_for = None
        if not self._must_cancel:
            self._started = True
            __emit_cpp__("this->_step(nullptr);")
            return
        thrown: Exception | None = self._cancelled_error()
        self._must_cancel = False
        if self._started:
            __emit_cpp__("this->_step(&thrown);")
            return
        __emit_cpp__("this->_coro = NatPy::rt::CoroutineImpl<T>();")
        self._loop._release(self)
        self._exception = thrown
        self._cancel(self._cancel_message)

    def _wait_for(self, waits_for: _AnyFuture) -> None:
        """Go on when `waits_for` is done."""
        if waits_for is self:
            self._refuse("Task cannot await on itself: " + self.get_name())
        elif waits_for._loop is not self._loop:
            self._refuse(self.get_name() + " got a Future attached to a different loop")
        else:
            self._waits_for = waits_for
            waits_for._add_waiter(self)
            if self._must_cancel and waits_for.cancel(self._cancel_message):
                self._must_cancel = False

    def _refuse(self, why: str) -> None:
        """Raise RuntimeError in its next step, where it awaits what it cannot."""
        self._exception = RuntimeError(why)
        self._must_cancel = True
        self._loop._ready.append(self)

    def _finish(self) -> None:
        self._loop._release(self)
        try:
            __emit_cpp__("""
            NatPy::rt::CoroutineImpl<T> ended = std::move(this->_coro);
            this->_value.emplace(ended.result());
            """)
        except CancelledError as exc:
            self._exception = exc
            self._cancel(self._cancel_message)
        except SystemExit as exc:
            super().set_exception(exc)
            raise
        except BaseException as exc:
            super().set_exception(exc)
        else:
            if self._must_cancel:
                self._must_cancel = False
                self._cancel(self._cancel_message)
            else:
                self._end(_FINISHED)

    def _drop(self) -> None:
        self._place = -1
        __emit_cpp__("this->_coro = NatPy::rt::CoroutineImpl<T>();")


async def _delegate[T](awaitable: Awaitable[T]) -> T:
    return await awaitable


def _ensure_future[T](awaitable: Awaitable[T], loop: AbstractEventLoop) -> Future[T]:
    if isinstance(awaitable, Future[T]):
        if awaitable._loop is not loop:
            raise ValueError("The future belongs to a different loop than the one specified as the loop argument")
        return awaitable
    if isinstance(awaitable, _Coroutine[T]):
        return Task[T](awaitable, loop)
    return Task[T](_delegate(awaitable), loop)


def ensure_future[T](coro_or_future: Awaitable[T]) -> Future[T]:
    """The future itself, or a task that awaits it."""
    return _ensure_future(coro_or_future, get_running_loop())


def isfuture(obj: object) -> bool:
    return isinstance(obj, _AnyFuture)


def create_task[T](coro: Coroutine[Any, Any, T], *, name: str | None = None) -> Task[T]:
    """Schedule `coro` on the running loop."""
    return Task[T](coro, get_running_loop(), name)


def current_task() -> _AnyFuture | None:
    """The task that runs this code."""
    loop = get_running_loop()
    found: _AnyFuture | None = None
    __emit_cpp__("if (loop->_current != nullptr) found = NatPy::rt::natpy_self_ref(loop->_current);")
    return found


def all_tasks() -> set[_AnyFuture]:
    """The tasks of the running loop that are not done."""
    return set(get_running_loop()._tasks)


async def sleep[T = None](delay: float, result: T = None) -> T:
    """Wait `delay` seconds and return `result`; `sleep(0)` lets the other ready tasks run once."""
    if delay <= 0:
        __emit_cpp__("co_await NatPy::rt::AsyncWait{};")
        return result
    if delay != delay:
        raise ValueError("Invalid delay: NaN (not a number)")
    loop = get_running_loop()
    wake = Future[bool](loop)
    timer = loop.call_later(delay, lambda: _wake(wake))
    try:
        await wake
    finally:
        timer.cancel()
    return result


def _wake(future: Future[bool]) -> None:
    if not future.done():
        future.set_result(True)


def run[T](main: Coroutine[Any, Any, T], *, debug: bool | None = None) -> T:
    """Run `main` on a new loop until it ends; then cancel the tasks left, close the async generators and the loop."""
    if _running_loop() is not None:
        main.close()
        raise RuntimeError("asyncio.run() cannot be called from a running event loop")
    runner = Runner()
    try:
        return runner.run(main)
    finally:
        runner.close()


def _cancel_all(loop: AbstractEventLoop) -> None:
    left = list(loop._tasks)
    if len(left) == 0:
        return
    for task in left:
        task.cancel()
    loop.run_until_complete(_all_done(left, loop))
    for task in left:
        if not task.cancelled() and task._exception is not None:
            loop._report("unhandled exception during asyncio.run() shutdown", task._exception)


async def _all_done(futures: list[_AnyFuture], loop: AbstractEventLoop) -> None:
    counter = _Countdown(len(futures), loop)
    for future in futures:
        future._add_waiter(counter)
    await counter._done


class _Countdown(_Ready):
    """`_done` ends once it ran `left` times."""

    _left: int
    _done: Future[bool]

    def __init__(self, left: int, loop: AbstractEventLoop) -> None:
        self._left = left
        self._done = Future[bool](loop)

    def _run(self) -> None:
        self._left -= 1
        if self._left == 0 and not self._done.done():
            self._done.set_result(True)


# ---- waiting for several ----


async def wait_for[T](fut: Awaitable[T], timeout: float | None) -> T:
    """Await `fut`; cancel it and raise `TimeoutError` if that takes longer than `timeout` seconds."""
    if timeout is not None and timeout <= 0:
        future = ensure_future(fut)
        if future.done():
            return future.result()
        await _cancel_and_wait(future)
        try:
            return future.result()
        except CancelledError as exc:
            raise TimeoutError() from exc
    async with Timeout(None if timeout is None else get_running_loop().time() + timeout):
        return await fut


async def _cancel_and_wait(future: _AnyFuture) -> None:
    loop = get_running_loop()
    waiter = _Countdown(1, loop)
    future._add_waiter(waiter)
    try:
        future.cancel()
        await waiter._done
    finally:
        future._remove_waiter(waiter)


_CREATED: Final[int] = 0
_ACTIVE: Final[int] = 1
_EXPIRING: Final[int] = 2
_EXPIRED: Final[int] = 3
_EXITED: Final[int] = 4


class Timeout:
    """Cancels what runs inside it at a deadline, and turns that into `TimeoutError`: `async with asyncio.timeout(1):`."""

    _when: float | None
    _status: int
    _timer: Handle | None
    _task: _AnyFuture | None
    _cancelling: int

    def __init__(self, when: float | None) -> None:
        self._when = when
        self._status = _CREATED
        self._timer = None
        self._task = None
        self._cancelling = 0

    def when(self) -> float | None:
        """The deadline, in the loop's time."""
        return self._when

    def reschedule(self, when: float | None) -> None:
        """Move the deadline."""
        if self._status != _ACTIVE:
            if self._status == _CREATED:
                raise RuntimeError("Timeout has not been entered")
            raise RuntimeError(f"Cannot change state of {self._status_name()} Timeout")
        self._when = when
        timer = self._timer
        if timer is not None:
            timer.cancel()
        self._timer = None
        if when is not None:
            loop = get_running_loop()
            if when <= loop.time():
                self._timer = loop.call_soon(lambda: self._on_timeout())
            else:
                self._timer = loop.call_at(when, lambda: self._on_timeout())

    def expired(self) -> bool:
        """Whether the deadline passed inside it."""
        return self._status == _EXPIRING or self._status == _EXPIRED

    def _status_name(self) -> str:
        return ("created", "active", "expiring", "expired", "finished")[self._status]

    async def __aenter__(self) -> Timeout:
        if self._status != _CREATED:
            raise RuntimeError("Timeout has already been entered")
        task = current_task()
        if task is None:
            raise RuntimeError("Timeout should be used inside a task")
        self._status = _ACTIVE
        self._task = task
        self._cancelling = task.cancelling()
        self.reschedule(self._when)
        return self

    async def __aexit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        timer = self._timer
        if timer is not None:
            timer.cancel()
            self._timer = None
        task = self._task
        if self._status == _EXPIRING and task is not None:
            self._status = _EXPIRED
            if task.uncancel() <= self._cancelling and isinstance(exc_value, CancelledError):
                raise TimeoutError() from exc_value
        elif self._status == _ACTIVE:
            self._status = _EXITED

    def _on_timeout(self) -> None:
        task = self._task
        if task is not None:
            task.cancel()
        self._status = _EXPIRING
        self._timer = None


def timeout(delay: float | None) -> Timeout:
    """`async with timeout(delay):` ends in `TimeoutError` if it takes longer than `delay` seconds."""
    return Timeout(None if delay is None else get_running_loop().time() + delay)


def timeout_at(when: float | None) -> Timeout:
    """The same with a deadline in the loop's time."""
    return Timeout(when)


async def wait[F: _AnyFuture](fs: Iterable[F], *, timeout: float | None = None,
                              return_when: str = ALL_COMPLETED) -> tuple[set[F], set[F]]:
    """Wait until all of `fs` are done, or the first is, or the first fails: the done ones and the others."""
    futures = set(fs)
    if len(futures) == 0:
        raise ValueError("Set of Tasks/Futures is empty.")
    if return_when not in (FIRST_COMPLETED, FIRST_EXCEPTION, ALL_COMPLETED):
        raise ValueError(f"Invalid return_when value: {return_when}")
    left = 0
    enough = False
    for future in futures:
        if not future.done():
            left += 1
        elif return_when == FIRST_COMPLETED or (return_when == FIRST_EXCEPTION and future._has_failed()):
            enough = True
    if left > 0 and not enough:
        loop = get_running_loop()
        done = Future[bool](loop)
        watches: list[_Watch] = []
        counter = _WaitState(left, return_when, done)
        for future in futures:
            if not future.done():
                watch = _Watch(counter, future)
                watches.append(watch)
                future._add_waiter(watch)
        timer: TimerHandle | None = None
        if timeout is not None:
            timer = loop.call_later(timeout, lambda: _wake(done))
        try:
            await done
        finally:
            if timer is not None:
                timer.cancel()
            for watch in watches:
                watch._future._remove_waiter(watch)
    finished: set[F] = set()
    pending: set[F] = set()
    for future in futures:
        (finished if future.done() else pending).add(future)
    return finished, pending


class _WaitState:
    _left: int
    _return_when: str
    _done: Future[bool]

    def __init__(self, left: int, return_when: str, done: Future[bool]) -> None:
        self._left = left
        self._return_when = return_when
        self._done = done


class _Watch(_Ready):
    _state: _WaitState
    _future: _AnyFuture

    def __init__(self, state: _WaitState, future: _AnyFuture) -> None:
        self._state = state
        self._future = future

    def _run(self) -> None:
        state = self._state
        state._left -= 1
        if state._left <= 0 or state._return_when == FIRST_COMPLETED or (
                state._return_when == FIRST_EXCEPTION and self._future._has_failed()):
            _wake(state._done)


# ---- gather ----


class _Gathering[R](Future[R]):
    """The future of a `gather`: `collect()` gives its result once every child is done."""

    _children: list[_AnyFuture]
    _collect: Callable[[], R]
    _left: int
    _cancel_requested: bool
    _keeps_failures: bool

    def __init__(self, children: list[_AnyFuture], collect: Callable[[], R], keeps_failures: bool) -> None:
        super().__init__()
        self._children = children
        self._collect = collect
        self._left = len(children)
        self._cancel_requested = False
        self._keeps_failures = keeps_failures
        if self._left == 0:
            self._store(collect())
            return
        done: list[_AnyFuture] = []
        for child in children:
            if child.done():
                done.append(child)
            else:
                child._add_waiter(_GatherChild[R](self, child))
        for child in done:
            self._child_done(child)

    def cancel(self, msg: str | None = None) -> bool:
        """Cancel the children; the gathering ends when they do."""
        if self._state != _PENDING:
            return False
        asked = False
        for child in self._children:
            if child.cancel(msg):
                asked = True
        if asked:
            self._cancel_requested = True
        return asked

    def _child_done(self, child: _AnyFuture) -> None:
        self._left -= 1
        if self._state != _PENDING:
            child._unseen = False
            return
        if not self._keeps_failures:
            if child.cancelled():
                self.set_exception(child._cancelled_error())
                return
            exc = child.exception()
            if exc is not None:
                self.set_exception(exc)
                return
        if self._left == 0:
            if self._cancel_requested:
                self.set_exception(child._cancelled_error())
            else:
                self._store(self._collect())


class _GatherChild[R](_Ready):
    _outer: _Gathering[R]
    _child: _AnyFuture

    def __init__(self, outer: _Gathering[R], child: _AnyFuture) -> None:
        self._outer = outer
        self._child = child

    def _run(self) -> None:
        self._outer._child_done(self._child)


def _gathered[T](aws: list[Awaitable[T]]) -> list[Future[T]]:
    """A future for each; a coroutine that is there twice runs once."""
    loop = get_running_loop()
    futures: list[Future[T]] = []
    for i in range(len(aws)):
        awaitable = aws[i]
        known: Future[T] | None = None
        if isinstance(awaitable, _Coroutine[T]) and awaitable._is_spent():
            for j in range(i):
                if aws[j] is awaitable:
                    known = futures[j]
        futures.append(_ensure_future(awaitable, loop) if known is None else known)
    return futures


def _erased[T](futures: list[Future[T]]) -> list[_AnyFuture]:
    return [f for f in futures]


def gather[T](*aws: Awaitable[T]) -> Future[list[T]]:
    """Run all of `aws` at once; their results, in the order given. The first exception ends it. The compiler calls one of
    the functions below for awaitables of different types and for `return_exceptions=True`."""
    futures = _gathered(aws)
    return _Gathering[list[T]](_erased(futures), lambda: [f.result() for f in futures], False)


def _gather_outcomes(*aws: _Outcome) -> Future[list[object | None]]:
    """`gather(..., return_exceptions=True)`: an exception is a result like any other."""
    children = [a._future for a in aws]
    return _Gathering[list[object | None]](children, lambda: [c._outcome() for c in children], True)


class _Outcome:
    """An argument of `_gather_outcomes`, as a future."""

    _future: _AnyFuture

    def __init__(self, future: _AnyFuture) -> None:
        self._future = future


def _outcome[T](awaitable: Awaitable[T]) -> _Outcome:
    return _Outcome(_ensure_future(awaitable, get_running_loop()))


def _gather2[A, B](a: Awaitable[A], b: Awaitable[B]) -> Future[tuple[A, B]]:
    loop = get_running_loop()
    fa = _ensure_future(a, loop)
    fb = _ensure_future(b, loop)
    children: list[_AnyFuture] = [fa, fb]
    return _Gathering[tuple[A, B]](children, lambda: (fa.result(), fb.result()), False)


def _gather3[A, B, C](a: Awaitable[A], b: Awaitable[B], c: Awaitable[C]) -> Future[tuple[A, B, C]]:
    loop = get_running_loop()
    fa = _ensure_future(a, loop)
    fb = _ensure_future(b, loop)
    fc = _ensure_future(c, loop)
    children: list[_AnyFuture] = [fa, fb, fc]
    return _Gathering[tuple[A, B, C]](children, lambda: (fa.result(), fb.result(), fc.result()), False)


def _gather4[A, B, C, D](a: Awaitable[A], b: Awaitable[B], c: Awaitable[C], d: Awaitable[D]) -> Future[tuple[A, B, C, D]]:
    loop = get_running_loop()
    fa = _ensure_future(a, loop)
    fb = _ensure_future(b, loop)
    fc = _ensure_future(c, loop)
    fd = _ensure_future(d, loop)
    children: list[_AnyFuture] = [fa, fb, fc, fd]
    return _Gathering[tuple[A, B, C, D]](children, lambda: (fa.result(), fb.result(), fc.result(), fd.result()), False)


def _gather5[A, B, C, D, E](a: Awaitable[A], b: Awaitable[B], c: Awaitable[C], d: Awaitable[D], e: Awaitable[E]) -> Future[tuple[A, B, C, D, E]]:
    loop = get_running_loop()
    fa = _ensure_future(a, loop)
    fb = _ensure_future(b, loop)
    fc = _ensure_future(c, loop)
    fd = _ensure_future(d, loop)
    fe = _ensure_future(e, loop)
    children: list[_AnyFuture] = [fa, fb, fc, fd, fe]
    return _Gathering[tuple[A, B, C, D, E]](children, lambda: (fa.result(), fb.result(), fc.result(), fd.result(), fe.result()), False)


def _gather6[A, B, C, D, E, F](a: Awaitable[A], b: Awaitable[B], c: Awaitable[C], d: Awaitable[D], e: Awaitable[E], f: Awaitable[F]) -> Future[tuple[A, B, C, D, E, F]]:
    loop = get_running_loop()
    fa = _ensure_future(a, loop)
    fb = _ensure_future(b, loop)
    fc = _ensure_future(c, loop)
    fd = _ensure_future(d, loop)
    fe = _ensure_future(e, loop)
    ff = _ensure_future(f, loop)
    children: list[_AnyFuture] = [fa, fb, fc, fd, fe, ff]
    return _Gathering[tuple[A, B, C, D, E, F]](children, lambda: (fa.result(), fb.result(), fc.result(), fd.result(), fe.result(), ff.result()), False)


def _gather7[A, B, C, D, E, F, G](a: Awaitable[A], b: Awaitable[B], c: Awaitable[C], d: Awaitable[D], e: Awaitable[E], f: Awaitable[F], g: Awaitable[G]) -> Future[tuple[A, B, C, D, E, F, G]]:
    loop = get_running_loop()
    fa = _ensure_future(a, loop)
    fb = _ensure_future(b, loop)
    fc = _ensure_future(c, loop)
    fd = _ensure_future(d, loop)
    fe = _ensure_future(e, loop)
    ff = _ensure_future(f, loop)
    fg = _ensure_future(g, loop)
    children: list[_AnyFuture] = [fa, fb, fc, fd, fe, ff, fg]
    return _Gathering[tuple[A, B, C, D, E, F, G]](children, lambda: (fa.result(), fb.result(), fc.result(), fd.result(), fe.result(), ff.result(), fg.result()), False)


def _gather8[A, B, C, D, E, F, G, H](a: Awaitable[A], b: Awaitable[B], c: Awaitable[C], d: Awaitable[D], e: Awaitable[E], f: Awaitable[F], g: Awaitable[G], h: Awaitable[H]) -> Future[tuple[A, B, C, D, E, F, G, H]]:
    loop = get_running_loop()
    fa = _ensure_future(a, loop)
    fb = _ensure_future(b, loop)
    fc = _ensure_future(c, loop)
    fd = _ensure_future(d, loop)
    fe = _ensure_future(e, loop)
    ff = _ensure_future(f, loop)
    fg = _ensure_future(g, loop)
    fh = _ensure_future(h, loop)
    children: list[_AnyFuture] = [fa, fb, fc, fd, fe, ff, fg, fh]
    return _Gathering[tuple[A, B, C, D, E, F, G, H]](children, lambda: (fa.result(), fb.result(), fc.result(), fd.result(), fe.result(), ff.result(), fg.result(), fh.result()), False)


def shield[T](arg: Awaitable[T]) -> Future[T]:
    """Await `arg` without cancelling it when the one who awaits is cancelled."""
    inner = ensure_future(arg)
    if inner.done():
        return inner
    outer = Future[T](inner._loop)
    link = _ShieldLink[T](inner, outer, False)
    inner._add_waiter(link)
    outer._add_waiter(_ShieldLink[T](inner, outer, True))
    return outer


class _ShieldLink[T](_Ready):
    _inner: Future[T]
    _outer: Future[T]
    _outer_ended: bool

    def __init__(self, inner: Future[T], outer: Future[T], outer_ended: bool) -> None:
        self._inner = inner
        self._outer = outer
        self._outer_ended = outer_ended

    def _run(self) -> None:
        if self._outer_ended or self._outer.done():
            return
        inner = self._inner
        if inner.cancelled():
            self._outer.cancel()
            return
        exc = inner.exception()
        if exc is not None:
            self._outer.set_exception(exc)
        else:
            self._outer.set_result(inner.result())


class _AsCompleted[T](Iterator[Coroutine[Any, Any, T]], AsyncIterator[Future[T]]):
    """What `as_completed` gives: `async for` has the futures as they end, `for` has coroutines to await in turn."""

    _left: int
    _done: Queue[Future[T] | None]
    _timer: TimerHandle | None

    def __init__(self, fs: Iterable[Awaitable[T]], timeout: float | None) -> None:
        loop = get_running_loop()
        self._done = Queue[Future[T] | None]()
        self._timer = None
        futures = _gathered(list(fs))
        self._left = len(futures)
        for future in futures:
            future.add_done_callback(lambda f: self._ended(f))
        if timeout is not None and self._left > 0:
            self._timer = loop.call_later(timeout, lambda: self._expired())
        self._waiting = len(futures)

    _waiting: int

    def _ended(self, future: Future[T]) -> None:
        if self._waiting == 0:
            return
        self._waiting -= 1
        self._done.put_nowait(future)
        timer = self._timer
        if self._waiting == 0 and timer is not None:
            timer.cancel()

    def _expired(self) -> None:
        for _ in range(self._waiting):
            self._done.put_nowait(None)
        self._waiting = 0

    async def _next_future(self) -> Future[T]:
        future = await self._done.get()
        if future is None:
            raise TimeoutError()
        return future

    async def _next_result(self) -> T:
        return (await self._next_future()).result()

    def __iter__(self) -> Iterator[Coroutine[Any, Any, T]]:
        return self

    def __next__(self) -> bool:
        if self._left == 0:
            return False
        self._left -= 1
        return True

    def __value__(self) -> Coroutine[Any, Any, T]:
        return self._next_result()

    async def __anext__(self) -> Future[T]:
        if self._left == 0:
            raise StopAsyncIteration()
        self._left -= 1
        return await self._next_future()


def as_completed[T](fs: Iterable[Awaitable[T]], *, timeout: float | None = None) -> _AsCompleted[T]:
    """Run `fs` at once and give each as it ends."""
    return _AsCompleted[T](fs, timeout)


class TaskGroup:
    """Tasks that end before the `async with` does. When one fails the others are cancelled, and the failures are raised
    together in an `ExceptionGroup`."""

    _loop: AbstractEventLoop | None
    _parent: _AnyFuture | None
    _tasks: list[_AnyFuture]
    _errors: list[Exception]
    _exit_error: Exception | None
    _entered: bool
    _exiting: bool
    _aborting: bool
    _parent_cancel_requested: bool
    _all_ended: Future[bool] | None

    def __init__(self) -> None:
        self._loop = None
        self._parent = None
        self._tasks = []
        self._errors = []
        self._exit_error = None
        self._entered = False
        self._exiting = False
        self._aborting = False
        self._parent_cancel_requested = False
        self._all_ended = None

    async def __aenter__(self) -> TaskGroup:
        if self._entered:
            raise RuntimeError("TaskGroup has already been entered")
        self._loop = get_running_loop()
        self._parent = current_task()
        if self._parent is None:
            raise RuntimeError("TaskGroup cannot determine the parent task")
        self._entered = True
        return self

    def create_task[T](self, coro: Coroutine[Any, Any, T], *, name: str | None = None) -> Task[T]:
        """Run `coro` in the group."""
        loop = self._loop
        if loop is None:
            coro.close()
            raise RuntimeError("TaskGroup has not been entered")
        if self._exiting and len(self._tasks) == 0:
            coro.close()
            raise RuntimeError("TaskGroup is finished")
        if self._aborting:
            coro.close()
            raise RuntimeError("TaskGroup is shutting down")
        task = loop.create_task(coro, name=name)
        self._tasks.append(task)
        task._add_waiter(_GroupChild(self, task))
        return task

    async def __aexit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self._exiting = True
        cancelled: CancelledError | None = None
        failure: Exception | None = None
        if isinstance(exc_value, CancelledError):
            cancelled = exc_value
        elif isinstance(exc_value, SystemExit):
            self._exit_error = exc_value
        elif isinstance(exc_value, Exception):
            failure = exc_value
        if exc_value is not None and not self._aborting:
            self._abort()
        while len(self._tasks) > 0:
            ended = self._all_ended
            if ended is None:
                ended = Future[bool]()
                self._all_ended = ended
            try:
                await ended
            except CancelledError as exc:
                if not self._aborting:
                    cancelled = exc
                    self._abort()
            self._all_ended = None
        exit_error = self._exit_error
        if exit_error is not None:
            raise exit_error
        parent = self._parent
        if parent is None:
            return
        if self._parent_cancel_requested and parent.uncancel() == 0:
            cancelled = None
        if cancelled is not None and len(self._errors) == 0:
            raise cancelled
        if failure is not None:
            self._errors.append(failure)
        if len(self._errors) > 0:
            if parent.cancelling() > 0:
                parent.uncancel()
                parent.cancel()
            raise ExceptionGroup("unhandled errors in a TaskGroup", self._errors) from None

    def _abort(self) -> None:
        self._aborting = True
        for task in self._tasks:
            if not task.done():
                task.cancel()

    def _task_done(self, task: _AnyFuture) -> None:
        self._tasks = [t for t in self._tasks if t is not task]
        ended = self._all_ended
        if ended is not None and len(self._tasks) == 0 and not ended.done():
            ended.set_result(True)
        if task.cancelled():
            return
        exc = task.exception()
        if exc is None:
            return
        self._errors.append(exc)
        if isinstance(exc, SystemExit) and self._exit_error is None:
            self._exit_error = exc
        parent = self._parent
        if parent is None:
            return
        if parent.done():
            task._loop._report("Task has errored out but its parent task is already completed", exc)
            return
        if not self._aborting and not self._parent_cancel_requested:
            self._abort()
            self._parent_cancel_requested = True
            parent.cancel()


class _GroupChild(_Ready):
    _group: TaskGroup
    _task: _AnyFuture

    def __init__(self, group: TaskGroup, task: _AnyFuture) -> None:
        self._group = group
        self._task = task

    def _run(self) -> None:
        self._group._task_done(self._task)


# ---- synchronization ----


class _Waiters:
    """The futures of the tasks that wait for something, first come first served."""

    _items: list[Future[bool]]
    _start: int

    def __init__(self) -> None:
        self._items = []
        self._start = 0

    def _add(self) -> Future[bool]:
        future = Future[bool]()
        self._items.append(future)
        return future

    def _remove(self, future: Future[bool]) -> bool:
        items = self._items
        for i in range(self._start, len(items)):
            if items[i] is future:
                if i == self._start:
                    self._start += 1
                    if self._start * 2 > len(items):
                        del items[:self._start]
                        self._start = 0
                else:
                    del items[i]
                return True
        return False

    def _waiting(self) -> bool:
        """Whether one waits that was not cancelled."""
        for i in range(self._start, len(self._items)):
            if not self._items[i].cancelled():
                return True
        return False

    def _count(self) -> int:
        return len(self._items) - self._start

    def _wake_first(self) -> None:
        """Wake the first, unless it was already."""
        if self._count() > 0:
            _wake(self._items[self._start])

    def _wake_next(self) -> bool:
        """Wake the first that was not yet; `False` if there is none."""
        for i in range(self._start, len(self._items)):
            if not self._items[i].done():
                self._items[i].set_result(True)
                return True
        return False


class Lock:
    """A lock for the tasks of a loop; `async with lock:`. It goes to the task that waited longest."""

    _waiters: _Waiters
    _locked: bool

    def __init__(self) -> None:
        self._waiters = _Waiters()
        self._locked = False

    def locked(self) -> bool:
        return self._locked

    async def acquire(self) -> bool:
        if not self._locked and not self._waiters._waiting():
            self._locked = True
            return True
        future = self._waiters._add()
        try:
            try:
                await future
            finally:
                self._waiters._remove(future)
        except CancelledError:
            if not self._locked:
                self._waiters._wake_first()
            raise
        self._locked = True
        return True

    def release(self) -> None:
        if not self._locked:
            raise RuntimeError("Lock is not acquired.")
        self._locked = False
        self._waiters._wake_first()

    async def __aenter__(self) -> None:
        await self.acquire()

    async def __aexit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.release()


class Event:
    """A flag that tasks wait for."""

    _waiters: _Waiters
    _value: bool

    def __init__(self) -> None:
        self._waiters = _Waiters()
        self._value = False

    def is_set(self) -> bool:
        return self._value

    def set(self) -> None:
        if not self._value:
            self._value = True
            while self._waiters._wake_next():
                pass

    def clear(self) -> None:
        self._value = False

    async def wait(self) -> bool:
        if self._value:
            return True
        future = self._waiters._add()
        try:
            await future
            return True
        finally:
            self._waiters._remove(future)


class Condition:
    """Tasks that wait, with a lock, for a notification."""

    _lock: Lock
    _waiters: _Waiters

    def __init__(self, lock: Lock | None = None) -> None:
        self._lock = Lock() if lock is None else lock
        self._waiters = _Waiters()

    def locked(self) -> bool:
        return self._lock.locked()

    async def acquire(self) -> bool:
        return await self._lock.acquire()

    def release(self) -> None:
        self._lock.release()

    async def wait(self) -> bool:
        """Release the lock, wait for a notification and take the lock again."""
        if not self.locked():
            raise RuntimeError("cannot wait on un-acquired lock")
        future = self._waiters._add()
        self.release()
        try:
            try:
                await future
            finally:
                self._waiters._remove(future)
                cancelled: CancelledError | None = None
                while True:
                    try:
                        await self.acquire()
                        break
                    except CancelledError as exc:
                        cancelled = exc
                if cancelled is not None:
                    raise cancelled
        except BaseException:
            # A notification that this task did not use goes to another.
            self._notify(1)
            raise
        return True

    async def wait_for(self, predicate: Callable[[], bool]) -> bool:
        """Wait until `predicate()` is true."""
        result = predicate()
        while not result:
            await self.wait()
            result = predicate()
        return result

    def notify(self, n: int = 1) -> None:
        if not self.locked():
            raise RuntimeError("cannot notify on un-acquired lock")
        self._notify(n)

    def _notify(self, n: int) -> None:
        woken = 0
        while woken < n and self._waiters._wake_next():
            woken += 1

    def notify_all(self) -> None:
        self.notify(self._waiters._count())

    async def __aenter__(self) -> None:
        await self.acquire()

    async def __aexit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.release()


class Semaphore:
    """Lets `value` tasks through at a time."""

    _value: int
    _waiters: _Waiters

    def __init__(self, value: int = 1) -> None:
        if value < 0:
            raise ValueError("Semaphore initial value must be >= 0")
        self._value = value
        self._waiters = _Waiters()

    def locked(self) -> bool:
        """Whether `acquire()` would wait."""
        return self._value == 0 or self._waiters._waiting()

    async def acquire(self) -> bool:
        if not self.locked():
            self._value -= 1
            return True
        future = self._waiters._add()
        try:
            try:
                await future
            finally:
                self._waiters._remove(future)
        except CancelledError:
            if future.done() and not future.cancelled():
                self._value += 1  # it was let through, and does not go
            raise
        finally:
            while self._value > 0 and self._wake_next():
                pass
        return True

    def release(self) -> None:
        self._value += 1
        self._wake_next()

    def _wake_next(self) -> bool:
        if not self._waiters._wake_next():
            return False
        self._value -= 1
        return True

    async def __aenter__(self) -> None:
        await self.acquire()

    async def __aexit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.release()


class BoundedSemaphore(Semaphore):
    """A Semaphore that is not released more often than acquired."""

    _bound: int

    def __init__(self, value: int = 1) -> None:
        super().__init__(value)
        self._bound = value

    def release(self) -> None:
        if self._value >= self._bound:
            raise ValueError("BoundedSemaphore released too many times")
        super().release()


class BrokenBarrierError(RuntimeError):
    """The barrier was broken or reset while tasks waited."""


_FILLING: Final[int] = 0
_DRAINING: Final[int] = 1
_RESETTING: Final[int] = 2
_BROKEN: Final[int] = 3


class Barrier:
    """`parties` tasks wait for each other."""

    _parties: int
    _condition: Condition
    _count: int
    _phase: int

    def __init__(self, parties: int) -> None:
        if parties < 1:
            raise ValueError("parties must be >= 1")
        self._parties = parties
        self._condition = Condition()
        self._count = 0
        self._phase = _FILLING

    @property
    def parties(self) -> int:
        return self._parties

    @property
    def n_waiting(self) -> int:
        """How many wait."""
        return self._count if self._phase == _FILLING else 0

    @property
    def broken(self) -> bool:
        return self._phase == _BROKEN

    async def wait(self) -> int:
        """Wait for all; the number of this one, from 0 to `parties - 1`."""
        async with self._condition:
            await self._condition.wait_for(lambda: self._phase != _DRAINING and self._phase != _RESETTING)
            self._check()
            index = self._count
            self._count += 1
            try:
                if index + 1 == self._parties:
                    self._phase = _DRAINING
                    self._condition.notify_all()
                else:
                    try:
                        await self._condition.wait_for(lambda: self._phase != _FILLING)
                    except CancelledError:
                        self._phase = _BROKEN
                        self._condition.notify_all()
                        raise
                    if self._phase == _BROKEN or self._phase == _RESETTING:
                        raise BrokenBarrierError("Abort or reset of barrier")
                return index
            finally:
                self._count -= 1
                if self._count == 0:
                    if self._phase == _RESETTING or self._phase == _DRAINING:
                        self._phase = _FILLING
                    self._condition.notify_all()

    def _check(self) -> None:
        if self._phase == _BROKEN:
            raise BrokenBarrierError("Barrier aborted")

    async def reset(self) -> None:
        """Make the tasks that wait raise BrokenBarrierError, and start again."""
        async with self._condition:
            if self._count > 0:
                if self._phase != _RESETTING:
                    self._phase = _RESETTING
            else:
                self._phase = _FILLING
            self._condition.notify_all()

    async def abort(self) -> None:
        """Break the barrier."""
        async with self._condition:
            self._phase = _BROKEN
            self._condition.notify_all()

    async def __aenter__(self) -> int:
        return await self.wait()

    async def __aexit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        pass


# ---- queues ----


class Queue[T]:
    """First in, first out. With a `maxsize` above 0, `put` waits while the queue is full."""

    _maxsize: int
    _items: list[T]
    _start: int
    _getters: _Waiters
    _putters: _Waiters
    _unfinished: int
    _finished: Event
    _is_shut_down: bool

    def __init__(self, maxsize: int = 0) -> None:
        self._maxsize = maxsize
        self._items = []
        self._start = 0
        self._getters = _Waiters()
        self._putters = _Waiters()
        self._unfinished = 0
        self._finished = Event()
        self._finished.set()
        self._is_shut_down = False

    def _take(self) -> T:
        item = self._items[self._start]
        self._start += 1
        if self._start * 2 > len(self._items):
            del self._items[:self._start]
            self._start = 0
        return item

    def _keep(self, item: T) -> None:
        self._items.append(item)

    @property
    def maxsize(self) -> int:
        return self._maxsize

    def qsize(self) -> int:
        return len(self._items) - self._start

    def empty(self) -> bool:
        return self.qsize() == 0

    def full(self) -> bool:
        return self._maxsize > 0 and self.qsize() >= self._maxsize

    async def put(self, item: T) -> None:
        """Add `item`, after waiting for room."""
        while self.full():
            if self._is_shut_down:
                raise QueueShutDown()
            putter = self._putters._add()
            try:
                await putter
            except BaseException:
                putter.cancel()
                self._putters._remove(putter)
                if not self.full() and not putter.cancelled():
                    self._wake(self._putters)
                raise
        self.put_nowait(item)

    def put_nowait(self, item: T) -> None:
        """Add `item`, or raise `QueueFull`."""
        if self._is_shut_down:
            raise QueueShutDown()
        if self.full():
            raise QueueFull()
        self._keep(item)
        self._unfinished += 1
        self._finished.clear()
        self._wake(self._getters)

    async def get(self) -> T:
        """Remove and return an item, after waiting for one."""
        while self.empty():
            if self._is_shut_down:
                raise QueueShutDown()
            getter = self._getters._add()
            try:
                await getter
            except BaseException:
                getter.cancel()
                self._getters._remove(getter)
                if not self.empty() and not getter.cancelled():
                    self._wake(self._getters)
                raise
        return self.get_nowait()

    def get_nowait(self) -> T:
        """Remove and return an item, or raise `QueueEmpty`."""
        if self.empty():
            if self._is_shut_down:
                raise QueueShutDown()
            raise QueueEmpty()
        item = self._take()
        self._wake(self._putters)
        return item

    @staticmethod
    def _wake(waiters: _Waiters) -> None:
        """Wake the first that still waits. Each leaves the line as it is woken, unlike those of a Lock."""
        while waiters._count() > 0:
            first = waiters._items[waiters._start]
            waiters._remove(first)
            if not first.done():
                first.set_result(True)
                break

    def task_done(self) -> None:
        """An item that was got is dealt with."""
        if self._unfinished <= 0:
            raise ValueError("task_done() called too many times")
        self._unfinished -= 1
        if self._unfinished == 0:
            self._finished.set()

    async def join(self) -> None:
        """Wait until every item put is dealt with."""
        if self._unfinished > 0:
            await self._finished.wait()

    def shutdown(self, immediate: bool = False) -> None:
        """`put` raises from now on, and `get` once the queue is empty; `immediate` drops what is there."""
        self._is_shut_down = True
        if immediate:
            while not self.empty():
                self._take()
                if self._unfinished > 0:
                    self._unfinished -= 1
            if self._unfinished == 0:
                self._finished.set()
        while self._getters._count() > 0:
            self._wake(self._getters)
        while self._putters._count() > 0:
            self._wake(self._putters)


class LifoQueue[T](Queue[T]):
    """Last in, first out."""

    def _take(self) -> T:
        return self._items.pop()


def _before[T](a: T, b: T) -> bool:
    __emit_cpp__("""
    if constexpr (NatPy::rt::NatpyPythonOrderable<T>) return NatPy::rt::natpy_less(a, b);
    else NatPy::rt::natpy_throw_unorderable<T>();
    """)
    return False


class PriorityQueue[T](Queue[T]):
    """The smallest first."""

    def _keep(self, item: T) -> None:
        heap = self._items
        heap.append(item)
        at = len(heap) - 1
        while at > 0:
            above = (at - 1) >> 1
            if not _before(item, heap[above]):
                break
            heap[at] = heap[above]
            at = above
        heap[at] = item

    def _take(self) -> T:
        heap = self._items
        last = heap.pop()
        if len(heap) == 0:
            return last
        smallest = heap[0]
        end = len(heap)
        at = 0
        child = 1
        while child < end:
            if child + 1 < end and not _before(heap[child], heap[child + 1]):
                child += 1
            heap[at] = heap[child]
            at = child
            child = 2 * at + 1
        while at > 0:
            above = (at - 1) >> 1
            if not _before(last, heap[above]):
                break
            heap[at] = heap[above]
            at = above
        heap[at] = last
        return smallest


# ---- threads ----


async def to_thread[T](func: Callable[[], T]) -> T:
    """Run `func()` on another thread and wait for it without holding the loop."""
    return await get_running_loop().run_in_executor(None, func)


class Runner:
    """`asyncio.run` in parts: several coroutines on one loop."""

    _loop: AbstractEventLoop | None
    _closed: bool

    def __init__(self, *, debug: bool | None = None) -> None:
        self._loop = None
        self._closed = False

    def __enter__(self) -> Runner:
        self.get_loop()
        return self

    def __exit__(self, exc_type: object | None, exc_value: object | None, traceback: object | None) -> None:
        self.close()

    def get_loop(self) -> AbstractEventLoop:
        if self._closed:
            raise RuntimeError("Runner is closed")
        loop = self._loop
        if loop is None:
            loop = new_event_loop()
            self._loop = loop
        return loop

    def run[T](self, coro: Coroutine[Any, Any, T]) -> T:
        """Run `coro` until it ends."""
        if _running_loop() is not None:
            raise RuntimeError("Runner.run() cannot be called from a running event loop")
        return self.get_loop().run_until_complete(coro)

    def close(self) -> None:
        """Cancel the tasks left, and close the async generators and the loop."""
        loop = self._loop
        self._loop = None
        self._closed = True
        if loop is None:
            return
        try:
            _cancel_all(loop)
            loop.run_until_complete(loop.shutdown_asyncgens())
            loop.run_until_complete(loop.shutdown_default_executor())
        finally:
            loop.close()
