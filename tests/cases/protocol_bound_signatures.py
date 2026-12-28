# natpy-test: kind=case expect=run
# summary: a class whose method fits its Protocol bound's by conversions C++ makes itself: a wider number or a base for a
#   parameter, a further one with a default, a narrower result; `def __init__[U]` in a class with no type parameters; and
#   `hash(None)` however the None is held
# exercises: 01-type-system/generics.md §3, 01-type-system/classes-inheritance.md §4a, 03-semantics/dunder-methods.md

from typing import Protocol

from test_registry import ITestRegistry


class Animal:
    def name(self) -> str:
        return "animal"


class Dog(Animal):
    def name(self) -> str:
        return "dog"


class Meets(Protocol):
    def score(self, n: int) -> float: ...

    def meet(self, d: Dog) -> Animal: ...

    def leave(self) -> None: ...


class Exact:
    def score(self, n: int) -> float:
        return n / 2

    def meet(self, d: Dog) -> Animal:
        return Animal()

    def leave(self) -> None:
        pass


class Wider:
    left: int = 0

    def score(self, amount: float, scale: int = 3) -> int:
        return int(amount * scale)

    def meet(self, d: Animal) -> Dog:
        return Dog()

    def leave(self) -> None:
        self.left += 1


def total[M: Meets](m: M, d: Dog) -> str:
    m.leave()
    return f"{m.score(4) > 1.5} {m.meet(d).name()}"


class Ordered(Protocol):
    def __lt__(self, other: object) -> bool: ...


class Money:
    cents: int

    def __init__(self, cents: int) -> None:
        self.cents = cents

    def __lt__(self, other: Money) -> bool:
        return self.cents < other.cents


def least[T: Ordered](a: T, b: T) -> T:
    return a if a < b else b


def test_signatures_that_fit() -> None:
    assert total(Exact(), Dog()) == "True animal"
    assert total(Wider(), Dog()) == "True dog"
    assert least(Money(3), Money(2)).cents == 2
    assert least("b", "a") == "a"


class Label:
    text: str
    size: int

    def __init__[U](self, u: U, size: int = 1) -> None:
        self.text = str(u)
        self.size = size


def test_init_with_its_own_type_parameter() -> None:
    assert Label(3).text == "3" and Label("a", 2).size == 2
    assert Label([1, 2], size=5).text == "[1, 2]"


def hash_of(x: object | None) -> int:
    return hash(x)


def test_hash_of_none() -> None:
    n: int | None = None
    s: str | None = None
    assert hash(None) == hash(None)
    assert hash_of(None) == hash(None) and hash(n) == hash(None) and hash(s) == hash(None)
    assert hash_of(3) == hash(3)


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_signatures_that_fit, test_signatures_that_fit.__name__)
    registry.add_test_method(test_init_with_its_own_type_parameter, test_init_with_its_own_type_parameter.__name__)
    registry.add_test_method(test_hash_of_none, test_hash_of_none.__name__)
