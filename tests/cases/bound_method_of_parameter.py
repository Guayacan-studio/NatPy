# natpy-test: kind=case expect=run
# summary: a bound method of a function parameter (or of a local that only borrows) is a Callable value that owns its
#   receiver, as an argument, in a keyword-only constructor call and in a returned closure; the parameter may be a
#   nullable one narrowed first
# exercises: 03-semantics/functions-and-calls.md
from __future__ import annotations
from typing import Callable, final
from test_registry import ITestRegistry


@final
class Clock:
    ticks: int

    def __init__(self, ticks: int) -> None:
        self.ticks = ticks

    def now(self) -> int:
        return self.ticks

    def plus(self, n: int) -> int:
        return self.ticks + n


class Plain:
    def value(self) -> int:
        return 5


class Holder:
    cb: Callable[[], int]

    def __init__(self, *, cb: Callable[[], int]) -> None:
        self.cb = cb


def take(f: Callable[[], int]) -> int:
    return f()


def take_binary(f: Callable[[int], int]) -> int:
    return f(10)


def use(clock: Clock) -> int:
    return take(clock.now)


def use_plain(p: Plain) -> int:
    return take(p.value)


def use_binary(clock: Clock) -> int:
    return take_binary(clock.plus)


def hold(clock: Clock) -> Holder:
    return Holder(cb=clock.now)


def keep(clock: Clock) -> Callable[[], int]:
    return clock.now


def use_nullable(clock: Clock | None) -> int:
    if clock is None:
        return -1
    return take(clock.now) + take_binary(clock.plus)


def test_nullable_parameter_receiver() -> None:
    assert use_nullable(None) == -1
    assert use_nullable(Clock(2)) == 14


def test_parameter_receiver() -> None:
    c = Clock(7)
    assert use(c) == 7
    assert use_plain(Plain()) == 5
    assert use_binary(c) == 17
    assert take(c.now) == 7


def test_receiver_outlives_the_borrow() -> None:
    h = hold(Clock(3))
    k = keep(Clock(4))
    assert h.cb() == 3
    assert k() == 4


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_parameter_receiver, test_parameter_receiver.__name__)
    registry.add_test_method(test_nullable_parameter_receiver, test_nullable_parameter_receiver.__name__)
    registry.add_test_method(test_receiver_outlives_the_borrow, test_receiver_outlives_the_borrow.__name__)
