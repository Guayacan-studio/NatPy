# Concurrency — Native OS Threads, No GIL

> NatPy's threading model: `threading.Thread` lowers to `std::thread`,
> `threading.Lock`/`RLock`/`Event` to the matching C++ standard
> synchronization primitives. There is no global interpreter lock, so
> Python code genuinely runs in parallel — a deliberate, observable
> deviation from CPython.

## 1. What "a thread" is

A `threading.Thread` is a real operating-system thread: `start()` spawns a
`std::thread` whose body invokes the thread object's virtual `run()`
method. Many tasks on one thread, which give each other control at an `await`, are
`asyncio`'s ([async.md](async.md)): its loop runs on whichever thread starts
it, `asyncio.to_thread` hands work to the threads of this model, and
`call_soon_threadsafe` is how one of them reaches a loop.

| Python | C++ backing |
|---|---|
| `threading.Thread` | `std::thread` |
| `threading.Lock` | `std::timed_mutex` + a held flag |
| `threading.RLock` | `std::recursive_timed_mutex` + owner / depth |
| `threading.Event` | `std::mutex` + `std::condition_variable` + `bool` |

The primitives live in `runtime/include/natpy_rt/threading.h`; the Python
surface is `runtime/python/natpy_stdlib/threading.py`.

## 2. Why native threads are sound on both memory backends

Both backends are already built for concurrent access, so a spawned thread
that allocates and mutates NatPy objects needs no extra machinery:

- **SGCL (default).** The collector already runs on its own background
  thread ([memory-model.md](../01-type-system/memory-model.md)). Every
  thread that touches the collector auto-registers through a
  `thread_local` on first allocation and deregisters when it exits, so a
  `std::thread` running NatPy code participates in collection normally.
- **`--no-gc` (atomic refcounting).** `object`'s reference count is a
  `std::atomic<uint32_t>` updated with `memory_order_acq_rel` on release —
  chosen precisely for cross-core visibility. Copying a `Ref<T>` across
  threads is already safe. Threads allocate and free without waiting for each other, and what is left of a large
  structure that one drops may be destroyed by another ([memory-model.md §4a, §4b](../01-type-system/memory-model.md)).

A spawned thread's closure holds a `Ref<Thread>` to its own thread object
(via `natpy_self_ref`), so the object outlives the thread on both
backends regardless of when the caller drops its handle.

### Reserved method names under `--no-gc`

The `--no-gc` `object` base exposes `retain()` / `release()` for its
refcount. `Ref<T>`'s plumbing routes those through helpers typed on
`const object*` so a pointee class may still declare its own ordinary
method named `release` (`threading.Lock.release()`) without hijacking
handle destruction. `retain` / `release` remain names to avoid as *field*
names on a reference class.

## 3. No GIL — a deviation from CPython

CPython serializes bytecode execution with the global interpreter lock:
only one thread interprets Python at a time. NatPy compiles to native code
with no interpreter and no GIL, so two `Thread`s execute in parallel on
separate cores.

Consequences:

- Code that is only accidentally correct because the GIL made a `+=`, a
  `list.append`, or a `dict` update effectively atomic is a genuine data
  race under NatPy. Guard shared mutable state with a `Lock`.
- Under the default backend a `__del__` runs on the collector's thread, in a program that starts none too. What it shares
  with the program needs an `RLock` ([dunder-methods.md §1](dunder-methods.md), "Which thread runs it").
- CPU-bound multithreaded code scales across cores, which CPython's cannot.
- Every fixture in `tests/cases/threading_wave6.py` that asserts an exact
  result across threads does so through a `Lock`; the CPython oracle
  reaches the same result via the GIL, NatPy via the mutex.

## 4. Daemon threads and process exit

- A **non-daemon** `Thread` that has been `start()`ed is waited for before
  the process exits, matching CPython's "wait for all non-daemon threads"
  rule. The last `natpy_rt_process_shutdown` ([shared-libraries.md
  I6](../04-compiler-internals/shared-libraries.md)) does it, in CPython's
  order: executor pools drain first, then the non-daemon threads finish,
  then the `atexit` callbacks run, and the collector stops last. As in
  CPython, an executor refuses new work from the drain on ("cannot schedule
  new futures after interpreter shutdown"), while an `atexit` callback may
  still start a thread, which is waited for too; a thread started after that
  wait, from a finalizer during the collector's last cycles, is refused. It waits
  on a completion record each thread sets once `run()` returned and it
  released its own reference to the `Thread`, so it waits correctly even
  for a thread whose `Thread` object is already gone. `join()` removes a
  thread from that registry.
- A **daemon** `Thread` is `detach()`ed at `start()` and is never waited
  for. When `main` returns it may be terminated mid-execution with no
  unwinding — the same hazard CPython documents for daemon threads. Do not
  rely on a daemon thread's cleanup code running.
- `Thread.join()` waits for the thread, daemon or not, through the same
  completion record, and may be called from several threads at once. As in
  CPython it raises `RuntimeError` for a thread that was never started and for
  the calling thread itself, and `run()` releases the `target` once it returns
  or raises, so a finished `Thread` keeps nothing the target captured alive.
- `Thread.join(timeout=...)` waits on a completion signal the thread sets
  when `run()` returns (`std::thread` itself has no timed join): on timeout it
  returns with the thread still running, exactly as CPython does — check
  `is_alive()` afterwards.
- `~NatpyThread` (the raw handle) joins a still-joinable non-daemon thread
  and detaches a daemon one, so a `Thread` object collected before its
  thread finishes never triggers `std::terminate`. When the thread itself
  drops the last reference to its `Thread`, the destructor runs on that
  thread and detaches instead of joining itself. It detaches too where waiting
  could come at any allocation, among what an earlier release left on `--no-gc`
  (memory-model.md §4b): a thread whose handle dies has returned from `run()`,
  and process exit still waits for its end.

## 5. Intentionally excluded

- **`Thread(args=..., kwargs=...)`** — no heterogeneous `*args` static
  shape ([functions-and-calls.md §8](functions-and-calls.md)).
  Bind arguments with a zero-arg closure
  (`Thread(target=lambda: work(x, y))`), sound under by-value closure
  capture ([control-flow.md §2](control-flow.md)).
- **`current_thread()` / `main_thread()`** — deferred; materializing a
  `Thread` object for a thread this module did not spawn is not currently
  worth the cost. Use `threading.get_ident()`.
- **`Timer`, `local`** (thread-local storage), `settrace` / `setprofile`,
  `stack_size`, `excepthook`.
- **`Lock.release()` from a non-owning thread** — CPython's non-recursive
  `Lock` permits it; a `std::mutex` does not, so this is undefined under
  NatPy. `RLock.release()` off-owner is checked and raises `RuntimeError`,
  matching CPython.
- **`concurrent.futures`'s `Future.cancel()`/`add_done_callback()`,
  `shutdown(cancel_futures=...)` and `ProcessPoolExecutor`** — see §6.

## 6. Synchronization primitives and `concurrent.futures`

`threading` provides, beside `Lock`/`RLock`/`Event`:

| Python | C++ (`natpy_rt/threading.h`) | Notes |
|---|---|---|
| `Condition(lock=None)` | `NatpyCondition`: a FIFO ticket queue under a `std::mutex` + `std::condition_variable` | Over an `RLock` (the default) or a `Lock`. `wait()` takes its ticket *before* releasing the user lock, so a `notify()` between the release and the wait is never lost; `notify(n)` wakes the `n` longest waiters, and a timed-out waiter leaves the queue. `wait()` releases every level of an `RLock` and restores them. Over a `Lock`, "held" is all that is checked (a `Lock` has no owner). |
| `Semaphore(value=1)` / `BoundedSemaphore` | `NatpySemaphore` | `BoundedSemaphore.release()` past the initial value raises `ValueError`. |
| `Barrier(parties, action=None, timeout=None)` | `NatpyBarrier`: CPython's filling/draining/resetting/broken state machine | `wait()` returns the arrival index; the last arrival runs `action`, and a thread arriving meanwhile joins the next generation. A timeout, an exception from `action` or `abort()` breaks it (`BrokenBarrierError`) until `reset()`. |

`concurrent.futures.ThreadPoolExecutor(max_workers=None)` runs callables on a
`NatpyWorkPool`: a task deque and up to `max_workers` `std::thread`s (default
`min(32, cores + 4)`, as CPython), started as submissions need them.
`shutdown(wait=True)` — also what leaving a `with` block does — stops intake,
lets queued tasks finish and waits for the workers. The workers are detached
threads sharing the queue with the executor, so either may go last: dropping the
executor without `shutdown()` (even from inside one of its own tasks) only stops
intake, as in CPython, and process exit waits for every pool's queued tasks
before it waits for the non-daemon threads (§4).

- **`submit(fn)`** takes a zero-argument callable and returns a `Future[R]`.
  Bind arguments with a lambda or `functools.partial`, as for `Thread`
  (no heterogeneous `*args`, [functions-and-calls.md §8](functions-and-calls.md)).
- **`map(fn, items, timeout=None, chunksize=1)`** submits every item at once and
  returns an iterator over the results in item order; an item's exception is
  re-raised when iteration reaches it, and `TimeoutError` is raised for a result
  not ready `timeout` seconds after the call. It takes one iterable (`zip`
  several first); `chunksize` is accepted and ignored, as CPython's thread pool
  ignores it.
- **`Future`** holds the return value and, separately, the exception the
  callable raised as a `std::exception_ptr`: `result()` rethrows it, so the
  caller's `except KeyError` sees the original class, and `exception()` returns
  it as a value. `done()`/`running()` report progress; `cancelled()` is always
  `False`.
- **`wait(fs, timeout=None, return_when=ALL_COMPLETED)`** and
  **`as_completed(fs, timeout=None)`** register one completion counter with
  every future, so they block instead of polling.
- A **`-> None` callable**'s results are values of `builtins._NoneType`
  ([generics.md §7a](../01-type-system/generics.md)), which print as `None`:
  `list(ex.map(update_row, rows))` is a list of `None`s, as in CPython.

## 7. What parallelises well

No GIL means a CPU-bound task genuinely runs on its own core, but the cost of
shared NatPy objects is real:

- **Every `Ref` copy is an atomic refcount update under `--no-gc`**
  (acquire/release ordering, §2), and several cores updating the count of the
  same object contend for one cache line. A hot loop that passes the same
  `list`, `dict` or class instance around, or builds and drops many objects,
  scales poorly.
- **Kernel bodies scale when they stay on scalars and flat storage**: indexing
  an `array`, a `list` of `@value_type` records, a `cython.libcpp.vector` or
  native scalars (`cython.float`, `cython.libc.stdint.*`), with the results
  written to disjoint index ranges. Split the work by range (one `submit` or
  `map` item per chunk of rows), not by element.
- **Shared mutable state needs a `Lock`.** There is no GIL to make `+=` or
  `list.append` atomic; disjoint ranges of one `array` need none.

## See also

- [memory-model.md](../01-type-system/memory-model.md) — why both backends
  are already thread-safe (SGCL collector thread; atomic refcount ordering).
- [control-flow.md](control-flow.md) — by-value closure capture (§2), the
  generator/coroutine lowering that is *not* a concurrency runtime (§3).
- [dunder-methods.md §9](dunder-methods.md) — `with` / `__enter__` /
  `__exit__` desugaring, used by `with lock:`.
- `runtime/python/natpy_stdlib/threading.py` — the `threading`
  module's implemented surface and scope.
