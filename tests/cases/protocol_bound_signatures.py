# natpy-test: kind=case expect=run
# summary: a class whose method fits its Protocol bound's by conversions C++ makes itself: a wider number or a base for a
#   parameter, that type or None, further ones the call leaves out, a narrower result; signatures left to the instantiation;
#   `def __init__[U]` in a class with no type parameters; and
#   `hash(None)` however the None is held
# exercises: 01-type-system/generics.md §3, 01-type-system/classes-inheritance.md §4a, 03-semantics/dunder-methods.md

from collections.abc import Iterator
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


class Reader(Protocol):
    def __init__(self) -> None: ...

    def adopt(self, d: Dog) -> int: ...

    def skip(self, n: int) -> int: ...

    def add(self, n: int) -> int: ...

    def any_of(self, n: int) -> int: ...

    def join(self, other: Reader) -> object: ...

    def again(self) -> Reader: ...

    def items(self, n: int) -> Iterator[int]: ...

    def walk(self) -> Iterator[int]:
        yield 0


class Book:
    def adopt(self, d: Dog | None) -> int:
        return 0 if d is None else 1

    def skip(self, n: int | None) -> int:
        return 0 if n is None else n

    def add(self, n: int, *ns: int, times: int = 1, **named: int) -> int:
        return (n + sum(ns)) * times + len(named)

    def any_of[U](self, n: U) -> int:
        return len(str(n))

    def join(self, other: Book) -> Book:
        return self

    def again(self) -> Book:
        return self

    def items(self, n: int) -> Iterator[int]:
        yield n

    def walk(self) -> Iterator[int]:
        yield 1
        yield 2


def read[R: Reader](r: R) -> int:
    return r.adopt(Dog()) + r.skip(10) + r.add(100) + r.any_of(12345) + next(r.items(1000)) + sum(r.walk())


class Keeps[T](Protocol):
    def put(self, x: T) -> int: ...


class KeepsInt(Protocol):
    def put(self, x: int) -> int: ...

    def last(self) -> int: ...


class Shelf[U]:
    v: U

    def __init__(self, v: U) -> None:
        self.v = v

    def put(self, x: U) -> int:
        self.v = x
        return 1

    def last(self) -> U:
        return self.v


def keeps_any[T: Keeps](p: T) -> T:
    return p


def keeps_int[T: KeepsInt](p: T) -> int:
    return p.put(3) + p.last()


def through[B](s: Shelf[B]) -> int:
    return keeps_int(s)


def test_signatures_left_to_the_instantiation() -> None:
    assert read(Book()) == 1119
    assert keeps_any(Shelf(4)).last() == 4
    assert through(Shelf(4)) == 4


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
    registry.add_test_method(test_signatures_left_to_the_instantiation, test_signatures_left_to_the_instantiation.__name__)
    registry.add_test_method(test_init_with_its_own_type_parameter, test_init_with_its_own_type_parameter.__name__)
    registry.add_test_method(test_hash_of_none, test_hash_of_none.__name__)
