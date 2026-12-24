# natpy-test: kind=case expect=run
# summary: fields and signatures of type `type[C]` whatever the order of the classes' names: before C, of the class itself,
#   nested in containers, in a dataclass, a value type and a generic
# exercises: 01-type-system/classes-inheritance.md
from __future__ import annotations

from dataclasses import dataclass

from natpy import value_type

from test_registry import ITestRegistry


class Registry:
    f: type[Shape]
    all: dict[str, type[Shape]]

    def __init__(self, f: type[Shape]) -> None:
        self.f = f
        self.all = {"f": f}

    def swap(self, t: type[Shape]) -> type[Shape]:
        old = self.f
        self.f = t
        return old


class Shape:
    kind: type[Shape] | None = None

    def same(self, t: type[Shape]) -> bool:
        return self.kind is t


class Square(Shape):
    pass


@dataclass
class Entry:
    cls: type[Shape]
    n: int = 1


@dataclass(frozen=True)
@value_type
class Cell:
    cls: type[Shape]
    n: int


class Grid:
    cells: list[Cell]

    def __init__(self) -> None:
        self.cells = [Cell(Square, 3)]


class Alpha[T]:
    cls: type[Zed]
    v: T

    def __init__(self, cls: type[Zed], v: T) -> None:
        self.cls = cls
        self.v = v


class Zed:
    pass


def test_type_fields() -> None:
    r = Registry(Square)
    assert r.f.__name__ == "Square" and r.swap(Shape) is Square and r.f is Shape and r.all["f"] is Square
    s = Shape()
    assert not s.same(Square)
    s.kind = Square
    assert s.same(Square) and not s.same(Shape)
    assert Entry(Square).cls.__name__ == "Square" and Grid().cells[0].cls is Square and Grid().cells[0].n == 3
    assert Alpha(Zed, 2).cls is Zed
    kinds: list[type[Shape]] = [Square, Shape]
    assert kinds[0] is Square and kinds[0].__name__ == "Square" and kinds[1] is Shape


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_type_fields, test_type_fields.__name__)
