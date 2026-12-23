# natpy-test: kind=case expect=run
# summary: overrides whose C++ return type differs from the slot's: generators, values boxed into `object`, a `range`
#   as a Sequence, runtime exception classes; abstract methods found in C3 order; constructors inherited from an
#   instantiated generic base
# exercises: 01-type-system/classes-inheritance.md, 03-semantics/control-flow.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Sequence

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


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_override_slots, test_override_slots.__name__)
    registry.add_test_method(test_abstract_diamond, test_abstract_diamond.__name__)
    registry.add_test_method(test_inherited_constructor, test_inherited_constructor.__name__)
