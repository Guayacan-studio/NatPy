# natpy-test: kind=case expect=run
# summary: a method, static method, class method or field whose name equals a module-level function does not capture a bare call to that function from inside the class
# exercises: 03-semantics/functions-and-calls.md, 01-type-system/classes-inheritance.md

from __future__ import annotations

from test_registry import ITestRegistry


def count(n: int) -> int:
    return n * 2


def size(s: str) -> int:
    return len(s) + 100


def label(n: int) -> str:
    return "fn" + str(n)


class Counter:
    size: int

    def __init__(self) -> None:
        self.size = 3

    def count(self, n: int) -> int:
        return count(n) + 1

    def size_of(self, s: str) -> int:
        return size(s) + self.size

    @staticmethod
    def label(n: int) -> str:
        return label(n) + "!"

    @classmethod
    def build(cls, n: int) -> str:
        return label(n) + "?" + cls.label(n)


class Sub(Counter):
    def count(self, n: int) -> int:
        return count(n) + super().count(n)


def test_method_shadows_function() -> None:
    c = Counter()
    assert c.count(5) == 11
    assert count(5) == 10
    assert c.size_of("ab") == 105
    assert Counter.label(1) == "fn1!"
    assert label(2) == "fn2"
    assert Counter.build(3) == "fn3?fn3!"
    assert Sub().count(2) == 4 + 5


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_method_shadows_function, test_method_shadows_function.__name__)
