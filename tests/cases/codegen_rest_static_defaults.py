# natpy-test: kind=case expect=run
# summary: a redefined static method whose *args follows a defaulted parameter
# exercises: 01-type-system/classes-inheritance.md §5e
from __future__ import annotations

from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class A:
    @staticmethod
    def kw(x: int, y: int = 2, *a: int) -> str:
        return "A" + str(len(a))

    def go(self) -> str:
        return self.kw(1) + self.kw(1, 2, 3)


class B(A):
    @staticmethod
    def kw(x: int, y: int = 2, *a: int) -> str:
        return "B" + str(len(a))


def test_s10() -> None:
    assert show(A().go(), B().go()) == ("A0A1 B0B1")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_s10, test_s10.__name__)
