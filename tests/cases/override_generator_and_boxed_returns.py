# natpy-test: kind=case expect=run
# summary: overrides whose C++ return type differs from the slot's: generators, values boxed into `object`, a `range`
#   as a Sequence, runtime exception classes; abstract methods found in C3 order; constructors inherited from an
#   instantiated generic base
# exercises: 01-type-system/classes-inheritance.md, 03-semantics/control-flow.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterable, Iterator, Sequence

from test_registry import ITestRegistry


class Base:
    def items(self) -> Iterator[int]:
        yield 1

    def any(self) -> object:
        return "base"

    def make(self) -> Callable[[], object]:
        return lambda: "base"

    def span(self) -> Sequence[int]:
        return [7]

    def fail(self) -> Exception:
        return Exception("base")


class ParseError(ValueError):
    pass


class Derived(Base):
    def items(self) -> Iterator[int]:
        yield 2
        yield 3

    def any(self) -> int:
        return 5

    def make(self) -> Callable[[], int]:
        return lambda: 6

    def span(self) -> range:
        return range(3)

    def fail(self) -> ValueError:
        return ParseError("derived")


class Leaf(Derived):
    def items(self) -> Iterator[int]:
        yield from super().items()
        yield 4


def test_override_slots() -> None:
    seen: list[str] = []
    bases: list[Base] = [Base(), Derived(), Leaf()]
    for b in bases:
        seen.append(f"{list(b.items())} {b.any()} {b.make()()} {list(b.span())} {b.fail()}")
    assert seen == [
        "[1] base base [7] base",
        "[2, 3] 5 6 [0, 1, 2] derived",
        "[2, 3, 4] 5 6 [0, 1, 2] derived",
    ], str(seen)
    assert Derived().any() + 1 == 6 and len(Leaf().span()) == 3 and list(Derived().items()) == [2, 3]


class Shape(ABC):
    @abstractmethod
    def draw(self) -> str: ...


class Named(Shape):
    pass


class Drawn(Shape):
    def draw(self) -> str:
        return "drawn"


class Button(Named, Drawn):
    pass


def test_abstract_diamond() -> None:
    s: Shape = Button()
    assert s.draw() == "drawn"


class Cell[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def get(self) -> T:
        return self.v


def nothing() -> None:
    pass


class AnyCell(Cell[object]):
    pass


class Gap(Cell[float | None]):
    pass


class Whole(Cell[float | None]):
    def get(self) -> float:
        return 2.5


def test_inherited_constructor() -> None:
    assert str(AnyCell(1).get()) == "1" and str(AnyCell("a").v) == "a"
    assert Gap(None).get() is None and Gap(1.5).get() == 1.5
    assert Cell[float | None](None).v is None and Cell[int | None](nothing()).v is None
    c: Cell[float | None] = Whole(None)
    assert c.get() == 2.5 and c.v is None


class Visitor[R](ABC):
    @abstractmethod
    def num(self, n: int) -> R: ...

    def both(self, d: R) -> R:
        return d


class NameVisitor(Visitor[Iterator[str]]):
    def num(self, n: int) -> Iterator[str]:
        yield str(n)

    def both(self, d: Iterator[str]) -> Iterator[str]:
        yield from d
        yield "end"


class LoudVisitor(NameVisitor):
    def num(self, n: int) -> Iterator[str]:
        yield from super().num(n)
        yield "!"


class Twice[T](Visitor[Iterator[T]]):
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def num(self, n: int) -> Iterator[T]:
        for _ in range(n):
            yield self.x


class Animal:
    def name(self) -> str:
        return "animal"


class Dog(Animal):
    def name(self) -> str:
        return "dog"


class Pack:
    def members(self) -> Iterable[Animal]:
        return [Animal()]

    def ids(self) -> Iterable[int]:
        return [1]

    def maybe(self) -> Iterator[int] | None:
        return None

    def boxed(self) -> object:
        return 1

    def some(self, n: int, *, k: int = 2) -> Iterable[int]:
        return [n]

    def pets(self) -> Iterator[Animal]:
        yield Animal()

    @staticmethod
    def made() -> Iterator[int]:
        return iter([1])


class DogPack(Pack):
    def members(self) -> Iterator[Dog]:
        yield Dog()

    def ids(self) -> Iterator[int]:
        yield 2

    def maybe(self) -> Iterator[int]:
        yield 3

    def boxed(self) -> Iterator[int]:
        yield 4

    def some(self, n: int, *, k: int = 2) -> Iterator[int]:
        for _ in range(k):
            yield n

    def pets(self) -> Iterator[Dog]:
        yield Dog()
        yield from super().pets()

    @staticmethod
    def made() -> Iterator[int]:
        yield 5


class BigPack(DogPack):
    def ids(self) -> Iterator[int]:
        yield from super().ids()
        yield 6


class Source[T]:
    def all(self) -> Iterable[T]:
        return []


class Pair[T](Source[T]):
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def all(self) -> Iterator[T]:
        yield self.x
        yield self.x


# The slot a generator fills returns the base's type parameter, an `Iterable`, an `object` or a nullable.
def test_generator_fills_any_slot() -> None:
    v: Visitor[Iterator[str]] = NameVisitor()
    assert list(v.num(3)) == ["3"] and list(v.both(iter(["a"]))) == ["a", "end"]
    v = LoudVisitor()
    assert list(v.num(3)) == ["3", "!"] and next(LoudVisitor().num(4)) == "4"
    t: Visitor[Iterator[int]] = Twice[int](7)
    assert list(t.num(2)) == [7, 7]
    p: Pack = DogPack()
    assert [a.name() for a in p.members()] == ["dog"] and [a.name() for a in p.pets()] == ["dog", "animal"]
    assert [a.name() for a in DogPack().members()] == ["dog"] and list(p.ids()) == [2] and next(DogPack().ids()) == 2
    m = p.maybe()
    assert m is not None and list(m) == [3] and p.boxed() != 1
    assert list(p.some(8)) == [8, 8] and list(p.some(8, k=1)) == [8] and list(DogPack().some(1, k=3)) == [1, 1, 1]
    assert list(DogPack.made()) == [5] and list(Pack.made()) == [1]
    p = BigPack()
    assert list(p.ids()) == [2, 6] and [i for i in BigPack().ids()] == [2, 6]
    s: Source[int] = Pair[int](1)
    assert list(s.all()) == [1, 1] and list(Pair("a").all()) == ["a", "a"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_override_slots, test_override_slots.__name__)
    registry.add_test_method(test_abstract_diamond, test_abstract_diamond.__name__)
    registry.add_test_method(test_inherited_constructor, test_inherited_constructor.__name__)
    registry.add_test_method(test_generator_fills_any_slot, test_generator_fills_any_slot.__name__)
