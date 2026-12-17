# natpy-test: kind=native-only expect=run
# summary: atexit -- register()/unregister() over a C++-side callback
#   vector run LIFO by a single std::atexit trampoline. native-only:
#   the exit-time side effect and its ordering cannot be asserted from
#   inside a self-checking fixture (the callbacks run after __main__
#   returns), and register takes no *args/**kwargs (gap 1), so a
#   CPython-differential shape isn't available. This fixture pins the
#   in-process contract (register/unregister of a module-level def do not
#   raise; unregister of a never-registered def is a harmless no-op) and
#   leaves one live callback so the trampoline actually fires at exit.
# exercises: 05-stdlib/modules.md's `atexit` row (Wave 4)

from __future__ import annotations
import atexit


_ran: list[int] = []


def _cb_a() -> None:
    _ran.append(1)


def _cb_b() -> None:
    _ran.append(2)


def _cb_never() -> None:
    _ran.append(99)


def test_register_does_not_raise() -> None:
    atexit.register(_cb_a)
    assert True


def test_unregister_of_unregistered_is_noop() -> None:
    atexit.unregister(_cb_never)
    assert True


def test_register_then_unregister_a_def() -> None:
    atexit.register(_cb_b)
    atexit.unregister(_cb_b)
    assert True


def __main__() -> int:
    test_register_does_not_raise()
    test_unregister_of_unregistered_is_noop()
    test_register_then_unregister_a_def()
    # _cb_a stays registered; the std::atexit trampoline runs it after
    # this returns. Nothing here asserts that it did (it cannot).
    return 0
