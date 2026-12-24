# natpy-test: kind=case expect=run
# summary: a value tested for a class unrelated to its own has the members of both: an interface, a mixin, a Protocol
# exercises: 01-type-system/nullability.md §4.1
from __future__ import annotations
from abc import ABC, abstractmethod
from typing import Protocol, runtime_checkable

from test_registry import ITestRegistry


class Drawable(ABC):
    @abstractmethod
    def draw(self) -> str: ...

    def twice(self) -> str:
        return self.draw() + self.draw()

    @property
    def tag(self) -> str:
        return "tag"


class Moves:
    def move(self, n: int) -> int:
        return n + 1


@runtime_checkable
class Loud(Protocol):
    def shout_it(self) -> str: ...


class Actor:
    name: str = "n"
    other: Actor | None = None


class Tool(Drawable):
    size: int = 4

    def draw(self) -> str:
        return "tool"


class Ship(Actor, Drawable, Moves):
    def draw(self) -> str:
        return "^" + self.name

    def shout_it(self) -> str:
        return "SHIP"


class Plain(Actor):
    def shout_it(self) -> str:
        return "PLAIN"


def show(a: Actor | None) -> str:
    if isinstance(a, Drawable) and a.name == "n":
        return a.draw() + a.twice() + a.tag + a.name
    return "-"


def both(a: Actor) -> str:
    if isinstance(a, Drawable) and isinstance(a, Moves):
        a.name = "z"
        return a.draw() + str(a.move(2))
    if not isinstance(a, Loud):
        return "quiet"
    return a.shout_it()


def guard(a: Actor) -> str:
    if not isinstance(a, Drawable):
        return "no"
    out = a.draw()
    while len(out) < 9:
        out += a.draw()
    return out


def field(a: Actor) -> str:
    if isinstance(a.other, Drawable):
        return a.other.draw() + a.other.name
    return "none"


def dead(a: Actor) -> int:
    return a.size if isinstance(a, Tool) else 0


def test_members_of_the_tested_class() -> None:
    assert show(Ship()) == "^n^n^ntagn" and show(Actor()) == "-" and show(None) == "-"
    assert both(Ship()) == "^z3" and both(Actor()) == "quiet" and both(Plain()) == "PLAIN"
    assert guard(Ship()) == "^n^n^n^n^n" and guard(Plain()) == "no"
    x = Actor()
    x.other = Ship()
    assert field(x) == "^nn" and field(Actor()) == "none" and dead(x) == 0
    assert [a.draw() for a in [Actor(), Ship()] if isinstance(a, Drawable)] == ["^n"]


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_members_of_the_tested_class, test_members_of_the_tested_class.__name__)
