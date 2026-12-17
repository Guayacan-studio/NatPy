# natpy-test: kind=case expect=run
# summary: the substitutes unions.md §7 names where a union is rejected -- a common base class in a list/field/return, and `object` narrowed with `isinstance` (value types included, a class tuple testing several members) -- and `X | None` everywhere
# exercises: 01-type-system/unions.md §7, 01-type-system/nullability.md §4

from __future__ import annotations
from test_registry import ITestRegistry


class Pet:
    def sound(self) -> str:
        return "?"


class Cat(Pet):
    def sound(self) -> str:
        return "meow"


class Dog(Pet):
    def sound(self) -> str:
        return "woof"


class Kennel:
    resident: Pet | None
    anything: object

    def __init__(self) -> None:
        self.resident = None
        self.anything = 0


def adopt(is_cat: bool) -> Pet:
    if is_cat:
        return Cat()
    return Dog()


def describe(x: object) -> str:
    if isinstance(x, int):
        return "int:" + str(x + 1)
    if isinstance(x, (str, float)):
        return "text-or-float"
    if isinstance(x, Cat):
        return "cat:" + x.sound()
    return "other"


def test_base_class_stands_for_the_union() -> None:
    pets: list[Pet] = [adopt(True), adopt(False), Cat()]
    assert [p.sound() for p in pets] == ["meow", "woof", "meow"]
    k = Kennel()
    assert k.resident is None
    k.resident = Dog()
    resident = k.resident
    assert resident is not None and resident.sound() == "woof"


def test_object_narrowed_with_isinstance() -> None:
    k = Kennel()
    k.anything = 41
    assert describe(k.anything) == "int:42"
    k.anything = "s"
    assert describe(k.anything) == "text-or-float"
    local: object = 2.5
    assert describe(local) == "text-or-float"
    local = Cat()
    assert describe(local) == "cat:meow"
    assert describe(Dog()) == "other"
    mixed: list[object] = [1, "a", Cat(), 2.0]
    assert [describe(m) for m in mixed] == ["int:2", "text-or-float", "cat:meow", "text-or-float"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_base_class_stands_for_the_union, test_base_class_stands_for_the_union.__name__)
    registry.add_test_method(test_object_narrowed_with_isinstance, test_object_narrowed_with_isinstance.__name__)
