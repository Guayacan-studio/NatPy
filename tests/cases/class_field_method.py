# natpy-test: kind=case expect=run
# summary: a simple class with a typed field and a method type-checks and executes correctly
# exercises: classes-inheritance.md, functions-and-calls.md
from __future__ import annotations
from test_registry import ITestRegistry


class Counter:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def increment(self, amount: int) -> int:
        self.value = self.value + amount
        return self.value


def test_class_field_method() -> None:
    c: Counter = Counter(0)
    result: int = c.increment(5)
    assert result == 5
    assert c.value == 5
    result2: int = c.increment(3)
    assert result2 == 8
    assert c.value == 8


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_class_field_method, test_class_field_method.__name__)
