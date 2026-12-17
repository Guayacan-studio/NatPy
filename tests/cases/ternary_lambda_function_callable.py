# natpy-test: kind=case expect=run
# summary: a conditional expression whose arms are a lambda and a function (a module function, a staticmethod) is a
#   Callable value: against an annotated Callable slot each arm converts into the slot's type, and with no slot the
#   ternary is the Callable both arms are -- the same parameters, the results joined (`Item` and `Item | None` give
#   `Item | None`, a `-> None` arm makes the result nullable, two classes meet at their common base) -- in either
#   order, and a lambda arm takes its parameter types from the function arm.
# exercises: 03-semantics/control-flow.md, 01-type-system/nullability.md, 03-semantics/functions-and-calls.md
from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Callable, Final

from natpy import value_type
from test_registry import ITestRegistry


class Item:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


class Animal:
    def sound(self) -> str:
        return "..."


class Dog(Animal):
    def sound(self) -> str:
        return "woof"


class Cat(Animal):
    def sound(self) -> str:
        return "meow"


@value_type
@dataclass(frozen=True)
class Point:
    x: int


def make_item(n: int) -> Item | None:
    return Item(n)


def no_item() -> Item | None:
    return None


def scaled_item(k: int) -> Item | None:
    return Item(k * 10) if k > 0 else None


def no_point() -> Point | None:
    return None


def make_cat() -> Cat:
    return Cat()


class Factory:
    @staticmethod
    def seven() -> Item | None:
        return Item(7)

    @staticmethod
    def nothing() -> Item | None:
        return None


def show(item: Item | None) -> int:
    return item.n if item is not None else -1


def point_x(p: Point | None) -> int:
    return p.x if p is not None else -1


# Not a constant, so both arms are typed and emitted.
LIVE: Final = len(sys.argv) < 1000
MODULE_PICK: Final[Callable[[], Item | None]] = (lambda: Item(3)) if LIVE else no_item
MODULE_JOIN: Final = Factory.nothing if LIVE else (lambda: Item(4))


def annotated(flag: bool) -> list[int]:
    a: Callable[[], Item | None] = (lambda: Item(1)) if flag else no_item
    b: Callable[[], Item | None] = no_item if flag else (lambda: Item(2))
    c: Callable[[], Item | None] = (lambda: make_item(3)) if flag else Factory.seven
    d: Callable[[], Item | None] = Factory.seven if flag else (lambda: Item(4))
    return [show(a()), show(b()), show(c()), show(d())]


def inferred(flag: bool) -> list[int]:
    a = (lambda: Item(1)) if flag else no_item
    b = no_item if flag else (lambda: Item(2))
    c = (lambda: Item(3)) if flag else Factory.seven
    d = Factory.nothing if flag else (lambda: Item(4))
    e = (lambda: make_item(5)) if flag else no_item
    return [show(a()), show(b()), show(c()), show(d()), show(e())]


def returned(flag: bool, n: int) -> Callable[[], Item | None]:
    return (lambda: Item(n)) if flag else Factory.nothing


def call_through(f: Callable[[], Item | None]) -> int:
    return show(f())


class Holder:
    factory: Callable[[], Item | None]

    def __init__(self, flag: bool, n: int) -> None:
        self.factory = Factory.seven if flag else (lambda: Item(n))


def test_an_annotated_slot_takes_either_arm() -> None:
    assert annotated(True) == [1, -1, 3, 7]
    assert annotated(False) == [-1, 2, 7, 4]


def test_with_no_slot_the_ternary_is_the_joined_callable() -> None:
    assert inferred(True) == [1, -1, 3, -1, 5]
    assert inferred(False) == [-1, 2, 7, 4, -1]


def test_return_argument_and_field_slots() -> None:
    assert show(returned(True, 8)()) == 8
    assert show(returned(False, 8)()) == -1
    assert call_through((lambda: Item(9)) if LIVE else Factory.nothing) == 9
    assert call_through(no_item if LIVE else (lambda: Item(9))) == -1
    assert show(Holder(True, 6).factory()) == 7
    assert show(Holder(False, 6).factory()) == 6


def test_module_level_ternaries() -> None:
    assert show(MODULE_PICK()) == 3
    assert show(MODULE_JOIN()) == -1


def test_a_lambda_arm_takes_its_parameters_from_the_function_arm() -> None:
    for flag in (True, False):
        f = (lambda k: Item(k)) if flag else scaled_item
        assert show(f(2)) == (2 if flag else 20)
        g = scaled_item if flag else (lambda k: None)
        assert show(g(3)) == (30 if flag else -1)


def test_value_type_and_class_results_join() -> None:
    for flag in (True, False):
        p = (lambda: Point(5)) if flag else no_point
        assert point_x(p()) == (5 if flag else -1)
        q: Callable[[], Point | None] = no_point if flag else (lambda: Point(6))
        assert point_x(q()) == (-1 if flag else 6)
        pet = (lambda: Dog()) if flag else make_cat
        assert pet().sound() == ("woof" if flag else "meow")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_an_annotated_slot_takes_either_arm, test_an_annotated_slot_takes_either_arm.__name__)
    registry.add_test_method(
        test_with_no_slot_the_ternary_is_the_joined_callable,
        test_with_no_slot_the_ternary_is_the_joined_callable.__name__,
    )
    registry.add_test_method(test_return_argument_and_field_slots, test_return_argument_and_field_slots.__name__)
    registry.add_test_method(test_module_level_ternaries, test_module_level_ternaries.__name__)
    registry.add_test_method(
        test_a_lambda_arm_takes_its_parameters_from_the_function_arm,
        test_a_lambda_arm_takes_its_parameters_from_the_function_arm.__name__,
    )
    registry.add_test_method(test_value_type_and_class_results_join, test_value_type_and_class_results_join.__name__)
