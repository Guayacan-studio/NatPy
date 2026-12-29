"""atexit -- run callbacks when the process exits.

Callbacks are held in a C++ ``std::vector<std::function<void()>>``
(``natpy_rt/atexit_native.h``), not a NatPy ``list``: ``list[T]`` requires
``T`` to be equality-comparable and ``std::function`` is not
(``tests/cases/test_registry.py`` notes the same).

They are run by the last ``natpy_rt_process_shutdown`` (``natpy_rt/process.h``),
which the generated ``main()`` calls once ``__main__()`` returns or raises
``SystemExit``: after every non-daemon thread is joined, as in CPython, and
before the collector stops -- **not** from a C ``std::atexit`` trampoline.
A ``std::atexit`` handler fires during C-runtime teardown, after the NatPy
object runtime (the SGCL collector) has shut down, so a callback touching
a GC-managed object would be a use-after-free. Callbacks run
last-in-first-out, matching CPython; an exception raised by one is
swallowed and the rest still run.

Deviations from CPython:

* **No ``*args`` / ``**kwargs``.** ``atexit.register(func, *args, **kwargs)``
  is not supported (functions-and-calls.md §8) -- ``func`` must be a zero-arg
  callable. Bind arguments with a closure: ``atexit.register(lambda:
  cleanup(path))``.
* **``unregister`` is best-effort by identity.** Only a plain,
  non-capturing callable -- a module-level ``def`` that lowers to a
  ``void(*)()`` -- has a comparable identity, so only those are actually
  removed. A closure or bound method passed to ``unregister`` is a no-op
  (it stays registered). CPython removes by ``==`` on the callable.
* The exit-time run happens on a normal return from ``__main__()`` and on
  ``sys.exit()`` (the caught ``SystemExit`` path), but NOT on
  ``std::abort`` / a fatal signal / ``os._exit``, same as CPython on a
  hard crash.
"""
from __future__ import annotations

from typing import Callable

from natpy import __cpp_include__, __emit_cpp__


__cpp_include__("<natpy_rt/atexit_native.h>")


def register(func: Callable[[], None]) -> Callable[[], None]:
    """Register ``func`` (a zero-arg callable) to run at process exit.
    Returns ``func`` unchanged, so it works as a decorator."""
    __emit_cpp__("NatPy::rt::atexit_rt::add(func);")
    return func


def unregister(func: Callable[[], None]) -> None:
    """Remove ``func`` from the exit-callback list if it is there (see the
    module docstring's best-effort-identity deviation). Never raises if
    ``func`` was not registered."""
    __emit_cpp__("NatPy::rt::atexit_rt::remove(func);")
