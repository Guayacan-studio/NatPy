# natpy-test: kind=case expect=run
# summary: value types whose methods take one another, that hold a tuple of a reference class, and variables that hold
#   classes
# exercises: 03-semantics/modules.md
from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from natpy import value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class Obj:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@value_type
@dataclass
class A:
    x: int

    def m(self, o: B) -> int:
        return self.x + o.y


@value_type
@dataclass
class B:
    y: int

    def m(self, o: A) -> int:
        return self.y - o.x


@value_type
@dataclass
class Hold:
    t: tuple[Obj, int]

    def z(self, *xs: Zed) -> int:
        return len(xs)


@value_type
@dataclass
class Zed:
    k: int


KS: type[str] = str


KI: Final = int


KC: type[Obj] = Obj


def gen[T](x: T, *ys: A) -> T:
    return x


def test_n1() -> None:
    assert show(
        A(1).m(B(2)), B(5).m(A(1)), Hold((Obj(3), 4)).t[0].n, Hold((Obj(3), 4)).z(Zed(1)), KS.__name__, gen(3)
    ) == ("3 4 3 1 str 3")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_n1, test_n1.__name__)
