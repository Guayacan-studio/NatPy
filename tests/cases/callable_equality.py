# natpy-test: kind=case expect=run
# summary: `==`/`!=` on Callable[...] values compares identity -- a plain function by its function
# pointer and a bound method by its (receiver, underlying method) pair, matching CPython's own
# instancemethod equality; an unsubscribe-by-identity pattern (holder.fn == callback) works for both.
# exercises: 03-semantics/operators-dunders.md, 04-compiler-internals/known-gaps.md

from __future__ import annotations
from test_registry import ITestRegistry
from typing import Callable


def twice(x: int) -> int:
    return x * 2


def thrice(x: int) -> int:
    return x * 3


def test_plain_function_equality() -> None:
    a: Callable[[int], int] = twice
    b: Callable[[int], int] = twice
    c: Callable[[int], int] = thrice
    assert a == b
    assert not (a != b)
    assert a != c
    assert not (a == c)


class Counter:
    total: int

    def __init__(self, start: int) -> None:
        self.total = start

    def add(self, x: int) -> int:
        self.total = self.total + x
        return self.total

    def bound_add(self) -> Callable[[int], int]:
        return self.add


def test_bound_method_equality_same_receiver() -> None:
    c: Counter = Counter(0)
    m1: Callable[[int], int] = c.add
    m2: Callable[[int], int] = c.add
    assert m1 == m2
    assert not (m1 != m2)


def test_bound_method_equality_different_receiver() -> None:
    a: Counter = Counter(0)
    b: Counter = Counter(0)
    m1: Callable[[int], int] = a.add
    m2: Callable[[int], int] = b.add
    assert m1 != m2
    assert not (m1 == m2)


class _ChangedCallbackHolder:
    fn: Callable[[int], None]

    def __init__(self, fn: Callable[[int], None]) -> None:
        self.fn = fn


class Emitter:
    __callbacks: list[_ChangedCallbackHolder]
    last: int

    def __init__(self) -> None:
        self.__callbacks = []
        self.last = -1

    def subscribe(self, callback: Callable[[int], None]) -> None:
        self.__callbacks.append(_ChangedCallbackHolder(callback))

    def unsubscribe(self, callback: Callable[[int], None]) -> None:
        i: int = 0
        while i < len(self.__callbacks):
            if self.__callbacks[i].fn == callback:
                del self.__callbacks[i]
                return
            i += 1

    def fire(self, value: int) -> None:
        for holder in self.__callbacks:
            holder.fn(value)


class Listener:
    seen: int

    def __init__(self) -> None:
        self.seen = -1

    def on_event(self, value: int) -> None:
        self.seen = value


def test_unsubscribe_by_bound_method_identity() -> None:
    emitter: Emitter = Emitter()
    listener: Listener = Listener()
    emitter.subscribe(listener.on_event)
    emitter.fire(7)
    assert listener.seen == 7

    emitter.unsubscribe(listener.on_event)
    emitter.fire(9)
    assert listener.seen == 7  # unchanged -- the callback was actually removed


class Meter:
    level: int

    def __init__(self) -> None:
        self.level = 0

    def read(self) -> int:
        return self.level

    def own_read(self) -> Callable[[], int]:
        return self.read

    @staticmethod
    def unit() -> int:
        return 1


class LoudMeter(Meter):
    pass


class FixedMeter(Meter):
    def read(self) -> int:
        return 9


def test_bound_method_of_self_equals_the_one_read_outside() -> None:
    m = Meter()
    inside: Callable[[], int] = m.own_read()
    outside: Callable[[], int] = m.read
    assert inside == outside
    assert hash(inside) == hash(outside)
    assert [inside].count(outside) == 1
    assert inside != Meter().own_read()


def test_inherited_bound_method_equality_through_a_base() -> None:
    loud = LoudMeter()
    base: Meter = loud
    a: Callable[[], int] = loud.read
    b: Callable[[], int] = base.read
    assert a == b
    assert hash(a) == hash(b)


def test_overridden_bound_method_equality_through_a_base() -> None:
    fixed = FixedMeter()
    base: Meter = fixed
    a: Callable[[], int] = fixed.read
    b: Callable[[], int] = base.read
    assert a() == b() == 9
    assert a == b
    assert a != fixed.unit


def test_static_method_is_one_callable() -> None:
    a: Callable[[], int] = Meter().unit
    b: Callable[[], int] = Meter().unit
    assert a == b
    assert a() == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_plain_function_equality, test_plain_function_equality.__name__)
    registry.add_test_method(test_bound_method_equality_same_receiver, test_bound_method_equality_same_receiver.__name__)
    registry.add_test_method(test_bound_method_equality_different_receiver, test_bound_method_equality_different_receiver.__name__)
    registry.add_test_method(test_unsubscribe_by_bound_method_identity, test_unsubscribe_by_bound_method_identity.__name__)
    registry.add_test_method(test_bound_method_of_self_equals_the_one_read_outside, test_bound_method_of_self_equals_the_one_read_outside.__name__)
    registry.add_test_method(test_inherited_bound_method_equality_through_a_base, test_inherited_bound_method_equality_through_a_base.__name__)
    registry.add_test_method(test_overridden_bound_method_equality_through_a_base,
                             test_overridden_bound_method_equality_through_a_base.__name__)
    registry.add_test_method(test_static_method_is_one_callable, test_static_method_is_one_callable.__name__)
