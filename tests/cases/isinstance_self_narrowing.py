# natpy-test: kind=case expect=run
# summary: isinstance(self, X) inside a method body narrows the implicit
#   `this` receiver correctly -- `this` is a raw pointer with no
#   `.operator->()`, unlike an ordinary Ref<T>/NullableRef<T> operand.
# exercises: memory-model.md's downcasting resolution
from __future__ import annotations
from test_registry import ITestRegistry


class Animal:
    def describe(self) -> str:
        if isinstance(self, Dog):
            return "dog:" + str(self.legs)
        return "animal"


class Dog(Animal):
    legs: int

    def __init__(self) -> None:
        self.legs = 4


def test_isinstance_self_narrowing() -> None:
    assert Animal().describe() == "animal"
    assert Dog().describe() == "dog:4"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_isinstance_self_narrowing, test_isinstance_self_narrowing.__name__)
