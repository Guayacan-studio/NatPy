# natpy-test: kind=case expect=run
# summary: an operator method without its operand, called by name; dataclass order over a plain base
# exercises: 01-type-system/classes-inheritance.md §5a
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


@value_type
@dataclass
class V:
    a: int

    def __radd__(self) -> int:
        return 1


class A:
    def __add__(self) -> bool:
        return True


class A1(A):
    x: int = 0


@dataclass(order=True)
class B:
    a: int


class A2:
    x: int = 0


@dataclass(order=True)
class C(A2):
    a: int = 1


def test_t5() -> None:
    assert show(V(1).__radd__(), A().__add__(), B(1) < B(2), C(1) < C(2)) == ("1 True True True")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_t5, test_t5.__name__)
