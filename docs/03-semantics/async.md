# `async` / `await`

`async def`, `await`, `async with`, `async for`, async generators and comprehensions, and the `asyncio` module with
CPython's order of execution. A coroutine is a C++20 coroutine. Awaiting one that does not wait costs about a call; a
program without async pays nothing, not even in compile time.

```python
import asyncio


async def fetch(name: str, delay: float) -> str:
    await asyncio.sleep(delay)
    return name.upper()


async def main() -> None:
    async with asyncio.timeout(5):
        a, b = await asyncio.gather(fetch("a", 0.2), fetch("b", 0.1))
    print(a, b)


def __main__() -> int:
    asyncio.run(main())
    return 0
```

## 1. Design

- **The fast path is a direct `await` of a call.** `await f(x)` makes no object: the callee starts on the caller's stack
  and, if it ends without waiting, hands its result back as a call does. Only a coroutine that waits makes its callers
  wait too (§4).
- **One thread, no atomics.** A loop and its tasks belong to the thread that runs the loop. Only what comes from another
  thread is locked (§13).
- **Order is CPython's.** What a task runs, when it gives control back and who goes next are those of CPython's `asyncio`, so
  a program prints the same.
- **Memory is the coroutine's.** Dropping a coroutine or a loop destroys what its frames hold, on both backends.

## 2. Lowering

Right after parsing (`src/frontend/desugar_async.cpp`), a module that uses async, or imports `asyncio`, is rewritten into
what the rest of the compiler reads:

- an `async def` is a `def` marked `is_async`, whose declared result is what a call gives: `Coroutine[T]` for `-> T`, and
  `AsyncGenerator[T]` for one that yields;
- `async for` is the `while` loop it means, and `async with` a `with` marked `is_async`;
- `await` stays, as the one new kind of typed node.

Such a module imports the stdlib module `_async`, which holds the classes behind this (`Coroutine`, `Awaitable`, `AsyncIterator`,
`AsyncIterable`, `AsyncGenerator`, `CancelledError`, `ExceptionGroup`, `StopAsyncIteration`) under the names that CPython has in `typing`,
`collections.abc` and `builtins`. The coroutine header, `natpy_rt/async.h`, comes only through it: it is not in
`natpy_rt/natpy.h` nor in the precompiled header.

## 3. `async def`

An `async def` may be a function, a method, a static or class method, generic, overloaded, an override, an interface's
abstract method, nested, or a `__call__`. Its parameters bind as any function's do
([functions-and-calls.md](functions-and-calls.md)). `-> T` names the result of the `await`, as in Python. An `async def` may
not be `__init__`, `__post_init__` or `__del__`, which nothing awaits, nor cached (`lru_cache`), since a coroutine is awaited once.

Each is emitted as two C++ functions (`src/codegen/coroutine_bodies.h`):

```cpp
// what any call but a direct `await` makes: an object
Ref<_Coroutine<int64_t>> f(int64_t n) noexcept {
    return natpy_make_ref<_Coroutine<int64_t>>(__natpy_coro_f(CoroStart::Later, n));
}
// the body: what `await f(n)` calls
CoroutineImpl<int64_t> __natpy_coro_f(CoroStart __natpy_start, int64_t n) {
    co_return (co_await __natpy_coro_g(CoroStart::Now, n)) + 1;
}
```

- A virtual method has a slot for each. A parameter is the coroutine's own (never borrowed): it outlives the call. A
  method's coroutine holds its receiver, unless whoever awaits it visibly does (`CoroStart::NowBorrowed`).
- **Overrides.** An override of an async method is async, and one of a plain method that returns an `Awaitable[T]` may be. It may
  narrow the result as any method does ([classes-inheritance.md](../01-type-system/classes-inheritance.md) §5c): what the
  two `await`s give is compared. The narrower one has a slot of its own, and the base's is a coroutine that awaits it and
  converts. In a generic class the result has to be the base's.
- **Variance** ([generic-variance.md](generic-variance.md)). An `Awaitable[Dog]`, a coroutine or an `AsyncIterator[Dog]` is one of
  `Animal`, and a class varies with the result of its `async def`s as with that of any method. One with an async generator of its
  type parameter is invariant in it: declare the method `def items(self) -> AsyncIterator[T]` where that matters.
- **A nested `async def`** captures by value like any closure ([control-flow.md](control-flow.md) §2), and its coroutine
  holds the closure. A nested async generator is not supported, as no nested
  generator is ([control-flow.md](control-flow.md) §3): write it at module level or as a method.
- **Decorators.** A user-defined decorator ([function-decorators.md](function-decorators.md)) sees a function that returns a
  coroutine, and its wrapper returns that coroutine. A wrapper that is itself an `async def`, and a decorator of
  `Callable[P, Awaitable[R]]`, are errors: the wrapper template is generic over the function's result alone.

A call runs nothing until somebody awaits it. **A call as a statement, and a coroutine as a condition, are errors**, where
CPython warns at run time that the coroutine was never awaited (`f()` for `await f()`). A coroutine that is kept and never
awaited is dropped in silence.

## 4. `await`

`await x` takes an `Awaitable[T]` and gives a `T`: a coroutine, a `Future[T]` or `Task[T]`, or an object with `__await__`. A nullable
operand has to be narrowed first. Awaiting a coroutine a second time raises `RuntimeError`.

**`__await__`** of a class of one's own is a generator in Python, `def __await__(self) -> Generator[Any, None, T]`. What such a
method does is delegate to other awaitables, and it compiles as the `async def` that awaits them: `yield from x.__await__()` and
`return x.__await__()` are `await x`, and a bare `yield` is one turn of the loop.

**The driver.** A task's step resumes the innermost coroutine that waits. When that ends, the driver resumes the one that
awaits it, in a loop, so that neither a deep chain nor a long one grows the stack; C++'s own symmetric transfer needs
guaranteed tail calls, which not every backend has. One that waits again ends the step, and every frame above is left
as it is.

**Frames.** Clang puts the frame of a directly awaited coroutine inside its caller's where it can
(`[[clang::coro_await_elidable]]`, from optimization level 1). Any other frame comes from a list of free ones per thread and
size. With the collector a frame is a managed object that its coroutine owns, so that the handles in it are traced and not
roots each.

## 5. Where an `await` may stand

Wherever Python allows one: in any operand, argument, subscript, condition, `if`/`else` branch, comparison chain, f-string,
comprehension, assignment target, `return`, `raise`, `assert`, `match` subject or guard, and in every clause of `try`, `with` and
loops, handlers and `finally` included. Operands run once and in order: what stands to the left of an `await` is read before
it waits, whatever other tasks do meanwhile. That takes a C++ local before the expression. In an operand that runs only
sometimes, a later operand of a condition's `and`/`or` has it in an `if` of its own, and the arm of a conditional expression or
the link of a comparison chain in a small coroutine around it; with nothing to read first, the `co_await` stands where the
`await` does, except among the values of a C++ braced list (a display, an f-string), which it goes ahead of too. `await` outside an `async def`, in a lambda, a default value or a plain nested `def` is an error.

A handler that waits keeps the exception it handles: a bare `raise` and the `__context__` of a new exception are its own,
whatever the other tasks handle in between.

## 6. `async with`

`async with E as x:` awaits `E.__aenter__()` and `E.__aexit__(...)`, both `async def`s, and is otherwise the `with` of
[dunder-methods.md](dunder-methods.md) §9: several items, `-> bool` that may swallow the exception, `-> None` that may not.

## 7. `async for` and async generators

`async for x in E:` takes an `AsyncIterable[T]`: an async generator, or an object whose `__aiter__` gives one with an
`async def __anext__(self) -> T` that raises `StopAsyncIteration` at the end. A class that has these methods and names no base is
given `AsyncIterable[T]` or `AsyncIterator[T]`. `aiter(x)`, `anext(it)` and `anext(it, default)` are supported.

An `async def` that yields is an async generator, declared `-> AsyncIterator[T]` or `-> AsyncGenerator[T, None]`. It may be a
function, a method or an override, and both yields and awaits. Each step runs in the task that asks for it. The loop over
one raises nothing at its end and steps it directly, also where its type is only an `AsyncIterator[T]`. As in any generator, there is no `asend` or `athrow`, and no `yield` in an
`except` or `finally` ([control-flow.md](control-flow.md) §3a).

**Closing.** A generator left half-way whose `finally` has to run is closed (`GeneratorExit` at the `yield`, then its `finally`,
which may await):

- by `await g.aclose()`;
- when the one loop over it is left by `break` or `return`, where the loop's iterable is a call: a task of its own closes
  it, as in CPython;
- otherwise, and when an exception leaves that loop, when the event loop shuts down (`asyncio.run` does it). CPython
  closes it as soon as its last reference is gone.

## 8. Comprehensions

`[f(x) async for x in E if await g(x)]`, and the same of sets and dicts, run as the loops they mean inside the function: an
`await` in one suspends it. **An asynchronous generator expression** (`(x async for x in E)`, or one with an `await` beyond its first
iterable) is an error: it is a nested async generator. Write an `async def` that yields, or a list comprehension.

## 9. The event loop

`asyncio.run(main())` makes a loop, runs the coroutine as a task, cancels what is left, closes the async generators and the
threads, and returns the result. `asyncio.Runner` does the same in parts, and `new_event_loop()` gives the loop itself:
`run_until_complete`, `run_forever`, `stop`, `close`, `call_soon`, `call_later`, `call_at`, `call_soon_threadsafe`,
`create_task`, `create_future`, `run_in_executor`, `time`, `set_exception_handler`.

A turn of the loop runs what was ready when it began, first come first served: the steps of tasks and the callbacks. What
becomes ready meanwhile waits for the next turn. Timers that are due join the end of the line, and only with nothing ready does
the loop wait.

Differences:

- **Callables take no arguments**, as for `threading.Thread`: `loop.call_soon(lambda: f(x))`.
- **`current_task()` and `all_tasks()` give `_AnyFuture`s**, the base of `Future[T]` and `Task[T]` with everything that does not
  depend on `T`.
- **The loop holds its tasks** until they end, where CPython may collect one that nobody else holds.
- **An exception handler is `handler(loop, message, exception)`**, not a dict. Without one, the message goes to standard error.
- `get_event_loop()` is `get_running_loop()`: a thread has no loop until one runs.
- `SystemExit` leaves the loop at once.

There are no streams, transports, subprocesses or signals, since the stdlib has no sockets
([scope-triage.md](../05-stdlib/scope-triage.md)); nor `contextvars`, debug mode, policies, eager tasks, `run_coroutine_threadsafe` and
`wrap_future`.

## 10. `gather`

`await asyncio.gather(a, b, ...)` runs its awaitables together, in tasks made in order.

- **Results of one type give a `list[T]`**, for any number of them, `*` included.
- **Results of different types give a tuple**, for up to 8: `name, n = await asyncio.gather(text(), number())` types both. CPython
  always gives a list, which has one static type here.
- **`return_exceptions=True` gives a `list[object | None]`** of results and exceptions, to take apart with `isinstance`. It has to
  be a literal, as it decides the type.

## 11. Cancellation

`task.cancel()` raises `CancelledError` where the task waits, at its next step. `cancelling()`, `uncancel()`, a message, a task
that refuses, and one that is cancelled before it starts follow CPython.

**`except Exception` does not catch a `CancelledError`** in a module that uses async, as in CPython, where it is a
`BaseException`. Here it derives from `Exception`, since `BaseException` is only a name for an `except`
([exceptions.md](../02-runtime-library/exceptions.md)); a handler for `BaseException`, a bare `except:` and one that names `CancelledError` catch
it. In a module without async `except Exception` does catch it, which only a callback or a plain function called with such an
exception in hand can show.

`ExceptionGroup` and `BaseExceptionGroup`, which `TaskGroup` raises, are plain classes with `message` and `exceptions`. There is no
`except*`: loop over `e.exceptions`.

## 12. What else `asyncio` has

`sleep`, `create_task`, `ensure_future`, `current_task`, `all_tasks`, `wait_for`, `timeout`, `timeout_at`, `wait`, `as_completed`, `shield`,
`TaskGroup`, `Future`, `Task`, `Lock`, `Event`, `Condition`, `Semaphore`, `BoundedSemaphore`, `Barrier`, `Queue`, `LifoQueue`, `PriorityQueue`, `to_thread`,
and their exceptions. Waiters are served in order, and a cancelled one passes its turn on.

## 13. Threads

- `await asyncio.to_thread(f)` and `loop.run_in_executor(pool, f)` run a callable without arguments on another thread, and the
  loop goes on. There is no GIL ([concurrency.md](concurrency.md)): what both sides touch needs a lock.
- **From another thread only `loop.call_soon_threadsafe` may be called.** Anything else on a loop, a task, a future or what
  synchronizes them is a data race; CPython's debug mode is what reports it there.
- Each thread may run a loop of its own.

## 14. A loop driven by a host

A user interface or a browser page has an event loop of its own, which must not be kept waiting.

**Any host**: call this at each frame, as in CPython. It runs one turn and does not wait:

```python
loop.call_soon(loop.stop)
loop.run_forever()
```

**`loop.run_hosted(schedule)`**, which CPython has not, does it without polling. It returns at once; `schedule(delay, tick)` asks the
host to call `tick()` once in `delay` seconds on this thread (never from inside `schedule`), and the loop asks again only when
it has something to do. What reaches the loop from outside its own callbacks does so through `call_soon_threadsafe`, which wakes
it; so `schedule` may be called on any thread.

**In the browser** the only thread is the page's and cannot wait, so `asyncio.run` raises `RuntimeError` once nothing is ready.
`run_hosted()` without an argument runs the loop on the page:

```python
def __main__() -> int:
    loop = asyncio.new_event_loop()
    loop.create_task(main())
    loop.run_hosted()
    return 0  # the page goes on, and the loop with it
```

The process does not shut down after `__main__` then, as the page outlives it: `atexit` callbacks do not run.

## 15. What the analyses know

- An `await` may raise, store anything and run any code: other tasks run. It ends what narrowing proved of attributes and
  module variables, and of no local ([noexcept-inference.md](../04-compiler-internals/noexcept-inference.md),
  [store-effects.md](../04-compiler-internals/store-effects.md)).
- The function that makes the coroutine is `noexcept` where making its arguments' copies is; its body never raises
  through the call, only through the `await`.
- Borrowing stays off in a coroutine's body, as in a generator's; moves at the last use apply
  ([refcount-elision.md](../04-compiler-internals/refcount-elision.md)).
- A coroutine that holds itself (`self.c = self.run()`, never awaited) is a cycle through a frame, which is a root on both backends: it leaks.
