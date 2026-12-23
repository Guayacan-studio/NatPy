# natpy-test: kind=case expect=run
# summary: methods with type parameters of their own dispatched on the dynamic class: the visitor over an abstract
#   hierarchy, overridden concrete methods, `super()`, results of every kind of type argument, bounded parameters
# exercises: 01-type-system/generics.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass

from natpy import value_type
from test_registry import ITestRegistry


class Visitor[R](ABC):
    @abstractmethod
    def num(self, e: Num) -> R: ...

    @abstractmethod
    def add(self, e: Add) -> R: ...


class Expr(ABC):
    @abstractmethod
    def accept[R](self, v: Visitor[R]) -> R: ...

    @abstractmethod
    def fold[R](self, leaf: Callable[[int], R], both: Callable[[int, int], R], start: R, scale: int = 1) -> tuple[R, int]: ...

    def twice[R](self, v: Visitor[R]) -> tuple[R, R]:
        return (self.accept(v), self.accept(v))


class Num(Expr):
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def accept[R](self, v: Visitor[R]) -> R:
        return v.num(self)

    def fold[R](self, leaf: Callable[[int], R], both: Callable[[int, int], R], start: R, scale: int = 1) -> tuple[R, int]:
        return (leaf(self.n * scale), 1) if self.n != 0 else (start, 0)


class Add(Expr):
    left: Expr
    right: Expr

    def __init__(self, left: Expr, right: Expr) -> None:
        self.left = left
        self.right = right

    def accept[S](self, v: Visitor[S]) -> S:
        return v.add(self)

    def fold[S](self, leaf: Callable[[int], S], both: Callable[[int, int], S], start: S, scale: int = 1) -> tuple[S, int]:
        a = self.left.fold(leaf, both, start, scale)
        b = self.right.fold(leaf, both, start, scale)
        return (both(a[1], b[1]), a[1] + b[1])


class Loud(Add):
    def accept[R](self, v: Visitor[R]) -> R:
        LOG.append("loud")
        return super().accept(v)


LOG: list[str] = []


class Eval(Visitor[int]):
    def num(self, e: Num) -> int:
        return e.n

    def add(self, e: Add) -> int:
        return e.left.accept(self) + e.right.accept(self)


class Show(Visitor[str]):
    depth: int = 0

    def num(self, e: Num) -> str:
        return str(e.n)

    def add(self, e: Add) -> str:
        self.depth += 1
        return "(" + e.left.accept(self) + "+" + e.right.accept(self) + ")"


class FirstZero(Visitor[Num | None]):
    def num(self, e: Num) -> Num | None:
        return e if e.n == 0 else None

    def add(self, e: Add) -> Num | None:
        found = e.left.accept(self)
        return found if found is not None else e.right.accept(self)


class Maybe(Visitor[float | None]):
    def num(self, e: Num) -> float | None:
        return None if e.n == 0 else 1.5 * e.n

    def add(self, e: Add) -> float | None:
        return e.right.accept(self)


@value_type
@dataclass(frozen=True)
class Span:
    lo: int
    hi: int


class Range(Visitor[Span]):
    def num(self, e: Num) -> Span:
        return Span(e.n, e.n)

    def add(self, e: Add) -> Span:
        a, b = e.left.accept(self), e.right.accept(self)
        return Span(min(a.lo, b.lo), max(a.hi, b.hi))


class Leaves(Visitor[list[int]]):
    def num(self, e: Num) -> list[int]:
        return [e.n]

    def add(self, e: Add) -> list[int]:
        return e.left.accept(self) + e.right.accept(self)


class Pairs(Visitor[tuple[int, str]]):
    def num(self, e: Num) -> tuple[int, str]:
        return (e.n, "n")

    def add(self, e: Add) -> tuple[int, str]:
        return (e.left.accept(self)[0] + e.right.accept(self)[0], "a")


def test_visitors() -> None:
    e: Expr = Add(Num(1), Loud(Num(0), Num(4)))
    assert e.accept(Eval()) + 1 == 6 and LOG == ["loud"]
    show = Show()
    assert e.accept(show).upper() == "(1+(0+4))" and show.depth == 2
    zero = e.accept(FirstZero())
    assert zero is not None and zero.n == 0 and Num(3).accept(FirstZero()) is None
    assert e.accept(Maybe()) == 6.0 and Num(0).accept(Maybe()) is None
    assert e.accept(Range()) == Span(0, 4) and e.accept(Leaves())[1:] == [0, 4] and e.accept(Pairs()) == (5, "a")
    assert e.twice(Eval()) == (5, 5) and [x.accept(Eval()) for x in [e, Num(7)]] == [5, 7]
    text = e.fold(lambda n: str(n), lambda a, b: f"<{a},{b}>", "-")
    assert text[0] + "!" == "<1,1>!" and text[1] == 2
    assert Num(2).fold(lambda n: n, lambda a, b: a + b, 9, 10) == (20, 1) and Num(0).fold(float, lambda a, b: 0.5, 9.5)[0] == 9.5


def evaluate[R](e: Expr, v: Visitor[R]) -> list[R]:
    return [e.accept(v)]


def test_dispatch_from_generic_code() -> None:
    assert evaluate(Add(Num(1), Num(2)), Eval())[0] + 1 == 4 and evaluate(Num(1), Show()) == ["1"]


class Animal:
    def name(self) -> str:
        return "animal"


class Dog(Animal):
    def name(self) -> str:
        return "dog"


class Shelter[T]:
    kept: list[T]

    def __init__(self) -> None:
        self.kept = []

    def pick[A: Animal](self, a: A, b: A | None, note: T) -> A:
        self.kept.append(note)
        return a

    def label[U](self, u: U) -> str:
        return "base " + str(u)


class Second[T](Shelter[T]):
    def pick[A: Animal](self, a: A, b: A | None, note: T) -> A:
        if b is not None:
            return b
        return super().pick(a, b, note)


class Numbered(Second[int]):
    def label[U](self, u: U) -> str:
        return "numbered " + str(u) + " " + super().label(u)


def test_overridden_concrete_methods() -> None:
    s: Shelter[int] = Second()
    a, b = Dog(), Dog()
    picked: Dog = s.pick(a, b, 1)
    assert picked is b and s.pick(a, None, 2) is a and s.kept == [2]
    n: Shelter[int] = Numbered()
    assert n.label(1.5) == "numbered 1.5 base 1.5" and s.label(None) == "base None" and n.pick(Animal(), b, 3).name() == "dog"
    plain: Shelter[str] = Shelter()
    assert plain.pick(a, b, "x") is a and plain.label("q") == "base q"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_visitors, test_visitors.__name__)
    registry.add_test_method(test_dispatch_from_generic_code, test_dispatch_from_generic_code.__name__)
    registry.add_test_method(test_overridden_concrete_methods, test_overridden_concrete_methods.__name__)
