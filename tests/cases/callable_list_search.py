# natpy-test: kind=case expect=run
# summary: list.index / list.remove / list.count / `in` find a `Callable` element by its identity (plain function or
#   bound method) whatever the callable's result type -- a `-> None` callback passed to a generic method (`index[U]`,
#   `remove[U]`) is the element type itself, not a `_NoneType`-returning wrapper that has lost the identity -- and the
#   unsubscribe-by-`remove` pattern of an event works for the first of several equal subscriptions
# exercises: 01-type-system/generics.md, 03-semantics/functions-and-calls.md, 05-stdlib/builtins.md
from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


class Listener:
    n: int

    def __init__(self) -> None:
        self.n = 0

    def on_a(self, x: int) -> None:
        self.n += x

    def on_b(self, x: int) -> None:
        self.n += 2 * x

    def get_a(self, x: int) -> int:
        return x


def note(x: int) -> None:
    pass


def other(x: int) -> None:
    pass


class Event:
    __callbacks: list[Callable[[int], None]]

    def __init__(self) -> None:
        self.__callbacks = []

    def subscribe(self, cb: Callable[[int], None]) -> None:
        self.__callbacks.append(cb)

    def unsubscribe(self, cb: Callable[[int], None]) -> None:
        self.__callbacks.remove(cb)

    def count(self) -> int:
        return len(self.__callbacks)

    def fire(self, x: int) -> None:
        for cb in self.__callbacks:
            cb(x)


def test_index_of_none_returning_bound_methods() -> None:
    h = Listener()
    xs: list[Callable[[int], None]] = []
    xs.append(h.on_a)
    xs.append(h.on_b)
    assert xs.index(h.on_a) == 0
    assert xs.index(h.on_b) == 1
    assert h.on_b in xs
    assert xs.count(h.on_b) == 1
    del xs[xs.index(h.on_b)]
    assert len(xs) == 1


def test_index_of_none_returning_functions() -> None:
    xs: list[Callable[[int], None]] = [note, other]
    assert xs.index(note) == 0
    assert xs.index(other) == 1
    xs.remove(note)
    assert len(xs) == 1
    assert xs.index(other) == 0


def test_index_of_value_returning_callables() -> None:
    h = Listener()
    xs: list[Callable[[int], int]] = [h.get_a]
    assert xs.index(h.get_a) == 0


def test_a_missing_callable_is_a_value_error() -> None:
    h = Listener()
    xs: list[Callable[[int], None]] = [h.on_a]
    raised = False
    try:
        xs.remove(h.on_b)
    except ValueError:
        raised = True
    assert raised
    assert len(xs) == 1


def test_event_unsubscribe_by_remove() -> None:
    a = Listener()
    b = Listener()
    ev = Event()
    ev.subscribe(a.on_a)
    ev.subscribe(b.on_a)
    ev.subscribe(a.on_b)
    ev.fire(1)
    assert a.n == 3
    assert b.n == 1
    ev.unsubscribe(b.on_a)
    ev.unsubscribe(a.on_a)
    assert ev.count() == 1
    ev.fire(1)
    assert a.n == 5
    assert b.n == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_index_of_none_returning_bound_methods, test_index_of_none_returning_bound_methods.__name__)
    registry.add_test_method(test_index_of_none_returning_functions, test_index_of_none_returning_functions.__name__)
    registry.add_test_method(test_index_of_value_returning_callables, test_index_of_value_returning_callables.__name__)
    registry.add_test_method(test_a_missing_callable_is_a_value_error, test_a_missing_callable_is_a_value_error.__name__)
    registry.add_test_method(test_event_unsubscribe_by_remove, test_event_unsubscribe_by_remove.__name__)
