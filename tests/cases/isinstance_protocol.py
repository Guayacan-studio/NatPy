# natpy-test: kind=case expect=run
# summary: isinstance against a `@runtime_checkable` Protocol finds the classes that have its methods without naming it
# exercises: 01-type-system/runtime-type-info.md §5b
from __future__ import annotations

from typing import Protocol, runtime_checkable

from test_registry import ITestRegistry


class Early:
    def render_glyph(self) -> str:
        return "early"


@runtime_checkable
class Glyph(Protocol):
    def render_glyph(self) -> str: ...


@runtime_checkable
class Movable(Protocol):
    def shift_glyph(self, dx: int, dy: int) -> None: ...

    def glyph_at(self) -> tuple[int, int]: ...


class Base:
    x: int = 0

    def render_glyph(self) -> str:
        return "base"


class Ship(Base):
    y: int = 0

    def render_glyph(self) -> str:
        return "^"

    def shift_glyph(self, dx: int, dy: int) -> None:
        self.x += dx
        self.y += dy

    def glyph_at(self) -> tuple[int, int]:
        return self.x, self.y


class Rock(Base):
    pass


class Mover:
    def shift_glyph(self, dx: int, dy: int) -> None:
        pass


class Whole(Mover):
    def glyph_at(self) -> tuple[int, int]:
        return 5, 5


class Box[T]:
    x: T

    def __init__(self, x: T) -> None:
        self.x = x

    def render_glyph(self) -> str:
        return f"[{self.x}]"


class Blob:
    pass


def show(a: object) -> str:
    return a.render_glyph() if isinstance(a, Glyph) else "-"


def go(a: object) -> str:
    if isinstance(a, Movable):
        a.shift_glyph(1, 2)
        return str(a.glyph_at())
    return "still"


def direct(d: Glyph) -> str:
    return d.render_glyph()


def test_protocol_members_make_the_class() -> None:
    xs: list[object] = [Ship(), Rock(), Base(), Early(), Blob(), 3, "s", Box(1), Mover(), Whole()]
    assert [show(x) for x in xs] == ["^", "base", "base", "early", "-", "-", "-", "[1]", "-", "-"]
    assert [go(x) for x in xs] == ["(1, 2)", *["still"] * 8, "(5, 5)"]
    assert direct(Ship()) == "^" and direct(Early()) == "early"
    b: Base = Ship()
    assert isinstance(b, Glyph) and b.render_glyph() == "^"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_protocol_members_make_the_class, test_protocol_members_make_the_class.__name__)
