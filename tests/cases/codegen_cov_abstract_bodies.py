# natpy-test: kind=case expect=run
# summary: an abstract method's own body runs where a subclass calls it through `super()`: a constructor, a property, a
#   method with a default argument, one that returns nothing, and one of a generic class
# exercises: 01-type-system/classes-inheritance.md, 03-semantics/dunder-methods.md
from __future__ import annotations

from abc import ABC, abstractmethod

from test_registry import ITestRegistry

log: list[str] = []


class A(ABC):
    n: int

    @abstractmethod
    def __init__(self) -> None:
        self.n = 3

    @property
    @abstractmethod
    def p(self) -> int:
        return 5

    @abstractmethod
    def name(self, k: int = 2) -> str:
        """The base's part."""
        return "A" * k

    @abstractmethod
    def close(self) -> None:
        log.append("close A")


class B(A):
    def __init__(self) -> None:
        super().__init__()

    @property
    def p(self) -> int:
        return super().p + 1

    def name(self, k: int = 2) -> str:
        return super().name(k) + "B"

    def close(self) -> None:
        super().close()


class G[T](ABC):
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    @abstractmethod
    def show(self, x: T) -> str:
        return str(x) + str(self.v)

    @abstractmethod
    def none(self) -> None: ...


class H(G[int]):
    def show(self, x: int) -> str:
        return super().show(x) + "H"

    def none(self) -> None:
        log.append("none")


def test_bodies() -> None:
    b = B()
    a: A = b
    assert b.n == 3 and a.p == 6 and a.name() == "AAB" and a.name(1) == "AB"
    a.close()
    h = H(4)
    h.none()
    assert h.show(5) == "54H" and log == ["close A", "none"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_bodies, test_bodies.__name__)
