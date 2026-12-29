# natpy-test: kind=case expect=run
# summary: functools.partial(f, a, b, kw=c) with any number of bound positional and keyword arguments, over functions, classes, bound methods and Callable values -- the result is a Callable of the remaining positional parameters, bound values are evaluated once when partial is called, so a partial built in a loop or comprehension keeps that iteration's values
# exercises: 03-semantics/functions-and-calls.md §12, 03-semantics/control-flow.md §2, runtime/python/natpy_stdlib/functools.py

from __future__ import annotations
import functools
from functools import partial
from typing import Callable
from test_registry import ITestRegistry


class Item:
    name: str
    price: int
    qty: int
    tag: str

    def __init__(self, name: str, price: int, qty: int = 1, tag: str = "") -> None:
        self.name = name
        self.price = price
        self.qty = qty
        self.tag = tag


def make_item(name: str, price: int, qty: int = 1, tag: str = "") -> Item:
    return Item(name, price, qty, tag)


def add3(a: int, b: int, c: int) -> int:
    return a * 100 + b * 10 + c


def greet(greeting: str, name: str, punct: str = "!") -> str:
    return greeting + ", " + name + punct


def record(sink: list[str], prefix: str, message: str) -> None:
    sink.append(prefix + message)


def only_keywords(a: int, *, scale: int, offset: int = 0) -> int:
    return a * scale + offset


class Ids:
    issued: int

    def __init__(self) -> None:
        self.issued = 0

    def next_id(self) -> int:
        self.issued += 1
        return self.issued


class Acc:
    base: int

    def __init__(self, base: int) -> None:
        self.base = base

    def add(self, a: int, b: int) -> int:
        return self.base + a * 10 + b

    def maker(self) -> Callable[[int], int]:
        return partial(self.add, 1)


def apply(f: Callable[[int], int], v: int) -> int:
    return f(v)


def describe(item: Item, times: int) -> str:
    return item.name * times


def keep_local(name: str) -> Callable[[int], str]:
    item = Item(name, 1)
    return partial(describe, item)


def keep_parameter(item: Item) -> Callable[[int], str]:
    return partial(describe, item)


def keep_computed(name: str) -> Callable[[int], str]:
    return partial(describe, Item(name + "!", 2))


def test_positional_binding() -> None:
    first: Callable[[int, int], int] = partial(add3, 1)
    assert first(2, 3) == 123
    second = partial(add3, 1, 2)
    assert second(3) == 123
    assert second(9) == 129
    third = partial(add3, 1, 2, 3)
    assert third() == 123
    assert apply(partial(add3, 4, 5), 6) == 456


def test_keyword_binding() -> None:
    sword = partial(make_item, "sword", price=10)
    item = sword()
    assert item.name == "sword" and item.price == 10 and item.qty == 1
    axe = partial(make_item, "axe", 5, tag="heavy")
    assert axe().tag == "heavy" and axe().price == 5
    hello = partial(greet, "Hello")
    assert hello("Bob") == "Hello, Bob!"
    asking = partial(greet, punct="?")
    assert asking("Hi", "Al") == "Hi, Al?"
    scaled = partial(only_keywords, scale=3)
    assert scaled(4) == 12
    shifted = partial(only_keywords, scale=2, offset=1)
    assert shifted(5) == 11


def test_a_list_of_creators_with_keywords() -> None:
    makers: list[Callable[[], Item]] = [
        partial(make_item, "a", 1),
        partial(make_item, "b", 2, qty=3),
        partial(make_item, name="c", price=4, tag="t"),
    ]
    made = [m() for m in makers]
    assert [i.name for i in made] == ["a", "b", "c"]
    assert [i.qty for i in made] == [1, 3, 1]
    assert made[2].tag == "t"
    first_maker = makers[0]
    assert made[0] is not first_maker()


def test_classes_and_methods() -> None:
    bow = partial(Item, "bow")
    item = bow(7)
    assert item.name == "bow" and item.price == 7
    c = Acc(1000)
    add_one = partial(c.add, 1)
    assert add_one(2) == 1012
    assert c.maker()(3) == 1013
    via_module = functools.partial(add3, 9)
    assert via_module(8, 7) == 987


def test_none_returning_target() -> None:
    sink: list[str] = []
    log = partial(record, sink, "m:")
    log("x")
    log("y")
    assert sink == ["m:x", "m:y"]


def test_bound_values_are_evaluated_once_and_captured() -> None:
    ids = Ids()
    p = partial(add3, ids.next_id(), 0)
    assert ids.issued == 1
    assert p(1) == 101
    assert p(2) == 102
    assert ids.issued == 1
    x = 5
    q = partial(add3, x, 0)
    x = 100
    assert q(1) == 501
    assert x == 100


def churn() -> int:
    total = 0
    for i in range(20):
        total += len([Item("z" * 30, i) for _ in range(5)])
    return total


def test_the_closure_keeps_what_it_binds_alive() -> None:
    a = keep_local("ab")
    b = keep_parameter(Item("cd", 3))
    c = keep_computed("ef")
    churn()
    assert a(2) == "abab"
    assert b(3) == "cdcdcd"
    assert c(2) == "ef!ef!"

def loop_scaled(factor: int, value: int) -> int:
    return factor * value


def loop_labelled(label: str, index: int, suffix: str = "") -> str:
    return label + str(index) + suffix


def loop_double(value: int) -> int:
    return value * 2


def loop_negate(value: int) -> int:
    return -value


def test_a_for_loop_binds_each_iteration() -> None:
    fs: list[Callable[[int], int]] = []
    for factor in range(1, 4):
        fs.append(partial(loop_scaled, factor))
    assert [f(10) for f in fs] == [10, 20, 30]


def test_a_comprehension_binds_each_element() -> None:
    fs = [partial(loop_scaled, factor) for factor in range(3)]
    assert [f(7) for f in fs] == [0, 7, 14]


def test_a_while_loop_and_keywords() -> None:
    fs: list[Callable[[str], str]] = []
    index = 0
    while index < 3:
        suffix = "!" * index
        fs.append(partial(loop_labelled, index=index, suffix=suffix))
        index += 1
    assert [f("row") for f in fs] == ["row0", "row1!", "row2!!"]


def test_a_rebound_callee_is_bound_too() -> None:
    fs: list[Callable[[], int]] = []
    for op in [loop_double, loop_negate]:
        fs.append(partial(op, 5))
    assert [f() for f in fs] == [10, -5]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_the_closure_keeps_what_it_binds_alive, test_the_closure_keeps_what_it_binds_alive.__name__)
    registry.add_test_method(test_positional_binding, test_positional_binding.__name__)
    registry.add_test_method(test_keyword_binding, test_keyword_binding.__name__)
    registry.add_test_method(test_a_list_of_creators_with_keywords, test_a_list_of_creators_with_keywords.__name__)
    registry.add_test_method(test_classes_and_methods, test_classes_and_methods.__name__)
    registry.add_test_method(test_none_returning_target, test_none_returning_target.__name__)
    registry.add_test_method(test_bound_values_are_evaluated_once_and_captured, test_bound_values_are_evaluated_once_and_captured.__name__)
    registry.add_test_method(test_a_for_loop_binds_each_iteration, test_a_for_loop_binds_each_iteration.__name__)
    registry.add_test_method(test_a_comprehension_binds_each_element, test_a_comprehension_binds_each_element.__name__)
    registry.add_test_method(test_a_while_loop_and_keywords, test_a_while_loop_and_keywords.__name__)
    registry.add_test_method(test_a_rebound_callee_is_bound_too, test_a_rebound_callee_is_bound_too.__name__)
