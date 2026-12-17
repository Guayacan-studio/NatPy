# natpy-test: kind=case expect=run
# summary: functools.partial evaluates its target once, when partial is called -- a call result, a constructor-bound method, a nested partial and a Callable field are not re-evaluated by each call of the result -- and the closure keeps the target's receiver (a parameter, `self`, a temporary) alive
# exercises: 03-semantics/functions-and-calls.md §12, 04-compiler-internals/refcount-elision.md

from __future__ import annotations
from functools import partial
from typing import Callable
from test_registry import ITestRegistry


class Log:
    events: int

    def __init__(self) -> None:
        self.events = 0

    def tick(self) -> int:
        self.events += 1
        return self.events


class Counter:
    n: int

    def __init__(self, log: Log) -> None:
        log.tick()
        self.n = 0

    def inc(self, step: int) -> int:
        self.n += step
        return self.n


class Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def add(self, a: int, b: int) -> int:
        return self.base + a * 10 + b

    def maker(self) -> Callable[[int], int]:
        return partial(self.add, 1)

    def bound(self) -> Callable[[], int]:
        return partial(base_of, self)


class Holder:
    cb: Callable[[int], int]

    def __init__(self, cb: Callable[[int], int]) -> None:
        self.cb = cb


def base_of(a: Acc) -> int:
    return a.base


def times(k: int) -> Callable[[int], int]:
    return lambda x: x * k


def three(a: int, b: int, c: int) -> int:
    return a * 100 + b * 10 + c


def make_adder(log: Log, k: int) -> Callable[[int], int]:
    log.tick()
    return lambda x: x + k


def side(log: Log) -> int:
    return log.tick()


def mk(a: Acc) -> Callable[[int], int]:
    return partial(a.add, 1)


def churn() -> int:
    total = 0
    for i in range(20):
        total += len([Acc(i) for _ in range(5)])
    return total


def test_call_result_target_is_called_once() -> None:
    log = Log()
    p = partial(make_adder(log, 1), 2)
    assert log.events == 1
    assert p() == 3
    assert p() == 3
    assert log.events == 1


def test_constructor_bound_method_keeps_one_object() -> None:
    log = Log()
    p = partial(Counter(log).inc, 1)
    assert log.events == 1
    assert p() == 1
    assert p() == 2
    assert p() == 3
    assert log.events == 1


def test_nested_partial_evaluates_its_bound_value_once() -> None:
    log = Log()
    outer = partial(partial(three, side(log)), 2)
    assert log.events == 1
    assert outer(3) == 123
    assert outer(4) == 124
    assert log.events == 1


def test_callable_field_target_is_read_once() -> None:
    h = Holder(times(2))
    p = partial(h.cb, 5)
    h.cb = times(100)
    assert p() == 10
    assert partial(h.cb, 5)() == 500


def test_receiver_is_evaluated_before_the_bound_values() -> None:
    log = Log()
    c = partial(Counter(log).inc, side(log))
    assert log.events == 2
    assert c() == 2
    assert c() == 4


def test_closure_keeps_its_receiver_alive() -> None:
    from_param = mk(Acc(100))
    from_self = Acc(200).maker()
    from_temporary = partial(Acc(300).add, 1)
    bound_self = Acc(400).bound()
    churn()
    assert bound_self() == 400
    assert from_param(2) == 112
    assert from_self(3) == 213
    assert from_temporary(4) == 314


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_call_result_target_is_called_once, test_call_result_target_is_called_once.__name__)
    registry.add_test_method(test_constructor_bound_method_keeps_one_object, test_constructor_bound_method_keeps_one_object.__name__)
    registry.add_test_method(test_nested_partial_evaluates_its_bound_value_once, test_nested_partial_evaluates_its_bound_value_once.__name__)
    registry.add_test_method(test_callable_field_target_is_read_once, test_callable_field_target_is_read_once.__name__)
    registry.add_test_method(test_receiver_is_evaluated_before_the_bound_values, test_receiver_is_evaluated_before_the_bound_values.__name__)
    registry.add_test_method(test_closure_keeps_its_receiver_alive, test_closure_keeps_its_receiver_alive.__name__)
