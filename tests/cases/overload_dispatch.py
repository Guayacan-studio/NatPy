# natpy-test: kind=case expect=run
# summary: typing.overload -- call sites bind statically to the first overload
#   (declaration order) whose parameters accept the argument types, and each
#   overload compiles to its own C++ overload whose body is the
#   implementation's body checked against that overload's parameter types,
#   with the isinstance() branches a parameter's static type rules out
#   dropped. Covers free functions, instance/static/class methods, value-type
#   and reference-class binary dunders (forward and reflected), a generic
#   class's overloads, divmod()'s
#   __divmod__/__rdivmod__ dispatch, augmented assignment, defaults taken
#   from the implementation, promotions/upcasts that must still select the
#   checker's overload in C++, and the dead-branch shapes (guard clause,
#   elif chain, `not isinstance`, `and` chain, ternary, tuple of classes).
# exercises: 03-semantics/functions-and-calls.md §11,
#   03-semantics/operators-dunders.md §1/§5

from __future__ import annotations

from dataclasses import dataclass
from typing import overload

from natpy import value_type
from test_registry import ITestRegistry


# ---- free functions ----

@overload
def describe(x: int) -> str: ...
@overload
def describe(x: float) -> str: ...
@overload
def describe(x: str) -> str: ...
def describe(x: int | float | str) -> str:
    if isinstance(x, int):
        return "int " + str(x)
    if isinstance(x, float):
        return "float " + str(x)
    return "str " + x


@overload
def twice(x: int) -> int: ...
@overload
def twice(x: str) -> str: ...
def twice(x: int | str) -> int | str:
    return x + x


@overload
def pad(x: int, width: int = ...) -> str: ...
@overload
def pad(x: str, width: int = ...) -> str: ...
def pad(x: int | str, width: int = 4) -> str:
    text: str = x if isinstance(x, str) else str(x)
    while len(text) < width:
        text = "." + text
    return text


def test_free_functions() -> None:
    assert describe(3) == "int 3"
    assert describe(2.5) == "float 2.5"
    assert describe("x") == "str x"
    assert twice(21) == 42
    # bool binds the first overload accepting it: `int` (bool is an int subclass)
    assert twice(True) == 2
    assert twice("ab") == "abab"
    t: int = twice(4)
    assert t == 8
    assert pad(7) == "...7"
    assert pad("ab", 3) == ".ab"
    assert pad(width=2, x=5) == ".5"


# ---- only a promotion reaches the float overload ----

@overload
def promote(x: float) -> str: ...
@overload
def promote(x: str) -> str: ...
def promote(x: float | str) -> str:
    if isinstance(x, str):
        return "s:" + x
    return "f:" + str(float(x) * 2)


def test_promotion() -> None:
    assert promote(1.25) == "f:2.5"
    assert promote(3) == "f:6.0"
    assert promote(False) == "f:0.0"
    assert promote("q") == "s:q"


# ---- methods ----

class Animal:
    def noise(self) -> str:
        return "..."


class Dog(Animal):
    def noise(self) -> str:
        return "woof"


class Registry:
    count: int

    def __init__(self) -> None:
        self.count = 0

    @overload
    def add(self, item: Animal) -> str: ...
    @overload
    def add(self, item: int) -> int: ...
    def add(self, item: Animal | int) -> str | int:
        self.count += 1
        if isinstance(item, int):
            return item * 10
        return item.noise()

    @overload
    @staticmethod
    def kind(x: int) -> str: ...
    @overload
    @staticmethod
    def kind(x: str) -> str: ...
    @staticmethod
    def kind(x: int | str) -> str:
        if isinstance(x, int):
            return "number"
        return "text"

    @overload
    @classmethod
    def make(cls, seed: int) -> Registry: ...
    @overload
    @classmethod
    def make(cls, seed: str) -> Registry: ...
    @classmethod
    def make(cls, seed: int | str) -> Registry:
        r = cls()
        r.count = seed if isinstance(seed, int) else len(seed)
        return r


def test_methods() -> None:
    r = Registry()
    # a Dog upcasts to the Animal overload
    assert r.add(Dog()) == "woof"
    assert r.add(Animal()) == "..."
    assert r.add(4) == 40
    assert r.count == 3
    assert Registry.kind(1) == "number"
    assert Registry.kind("a") == "text"
    assert r.kind(2) == "number"
    assert Registry.make(5).count == 5
    assert Registry.make("abc").count == 3


# ---- value-type dunders ----

@value_type
@dataclass(frozen=True)
class Span:
    us: int

    @overload
    def __truediv__(self, other: Span) -> float: ...
    @overload
    def __truediv__(self, other: int) -> Span: ...
    @overload
    def __truediv__(self, other: float) -> Span: ...
    def __truediv__(self, other: Span | int | float) -> float | Span:
        if isinstance(other, Span):
            return self.us / other.us
        elif isinstance(other, int):
            return Span(self.us // other)
        return Span(round(self.us / other))

    @overload
    def __mul__(self, other: int) -> Span: ...
    @overload
    def __mul__(self, other: float) -> Span: ...
    def __mul__(self, other: int | float) -> Span:
        if not isinstance(other, int):
            return Span(round(self.us * other))
        return Span(self.us * other)

    @overload
    def __rmul__(self, other: int) -> Span: ...
    @overload
    def __rmul__(self, other: float) -> Span: ...
    def __rmul__(self, other: int | float) -> Span:
        return self * other

    @overload
    def __sub__(self, other: Span) -> Span: ...
    @overload
    def __sub__(self, other: int) -> Span: ...
    def __sub__(self, other: Span | int) -> Span:
        amount: int = other.us if isinstance(other, Span) else other
        return Span(self.us - amount)

    @overload
    def __mod__(self, other: Span) -> Span: ...
    @overload
    def __mod__(self, other: int) -> int: ...
    def __mod__(self, other: Span | int) -> Span | int:
        if isinstance(other, Span) and other.us != 0:
            return Span(self.us % other.us)
        if isinstance(other, (Span, float)):
            return Span(0)
        return self.us % other

    @overload
    def __divmod__(self, other: Span) -> tuple[int, Span]: ...
    @overload
    def __divmod__(self, other: int) -> tuple[Span, Span]: ...
    def __divmod__(self, other: Span | int) -> tuple[int, Span] | tuple[Span, Span]:
        if isinstance(other, Span):
            q, r = divmod(self.us, other.us)
            return q, Span(r)
        q2, r2 = divmod(self.us, other)
        return Span(q2), Span(r2)

    @overload
    def __rdivmod__(self, other: int) -> tuple[int, int]: ...
    @overload
    def __rdivmod__(self, other: float) -> tuple[float, float]: ...
    def __rdivmod__(self, other: int | float) -> tuple[int, int] | tuple[float, float]:
        return divmod(other, self.us)


def test_value_type_dunders() -> None:
    elapsed = Span(150)
    duration = Span(600)
    ratio: float = elapsed / duration
    assert ratio == 0.25
    assert min(1.0, elapsed / duration) == 0.25
    assert duration * (elapsed / duration) == elapsed
    assert (duration / 4).us == 150
    assert (duration / 2.5).us == 240
    assert (duration / True).us == 600
    assert (elapsed * 2).us == 300
    assert (elapsed * 0.5).us == 75
    assert (3 * elapsed).us == 450
    assert (0.5 * duration).us == 300
    assert (duration - elapsed).us == 450
    assert (duration - 100).us == 500
    assert duration % Span(250) == Span(100)
    assert duration % 7 == 5
    q, r = divmod(duration, Span(250))
    assert q == 2
    assert r == Span(100)
    qs, rs = divmod(duration, 250)
    assert qs == Span(2)
    assert rs == Span(100)
    assert divmod(1000, duration) == (1, 400)
    assert divmod(1000.0, duration) == (1.0, 400.0)
    s = Span(90)
    s /= 3
    assert s.us == 30
    s *= 2.0
    assert s.us == 60
    s -= Span(10)
    assert s.us == 50
    f = elapsed / duration
    f *= 2
    assert f == 0.5


# ---- reference-class dunders ----

class Vec:
    x: float
    y: float

    def __init__(self, x: float, y: float) -> None:
        self.x = x
        self.y = y

    @overload
    def __add__(self, other: Vec) -> Vec: ...
    @overload
    def __add__(self, other: float) -> Vec: ...
    def __add__(self, other: Vec | float) -> Vec:
        if isinstance(other, Vec):
            return Vec(self.x + other.x, self.y + other.y)
        return Vec(self.x + other, self.y + other)

    @overload
    def __mul__(self, other: Vec) -> float: ...
    @overload
    def __mul__(self, other: float) -> Vec: ...
    def __mul__(self, other: Vec | float) -> float | Vec:
        return self.x * other.x + self.y * other.y if isinstance(other, Vec) else Vec(self.x * other, self.y * other)

    @overload
    def __rmul__(self, other: float) -> Vec: ...
    @overload
    def __rmul__(self, other: str) -> str: ...
    def __rmul__(self, other: float | str) -> Vec | str:
        if isinstance(other, str):
            return other + "*vec"
        return self * other


def test_reference_dunders() -> None:
    a = Vec(1.0, 2.0)
    b = Vec(3.0, 4.0)
    c = a + b
    assert c.x == 4.0 and c.y == 6.0
    d = a + 1
    assert d.x == 2.0 and d.y == 3.0
    dot: float = a * b
    assert dot == 11.0
    e = a * 2
    assert e.x == 2.0 and e.y == 4.0
    g = 3 * a
    assert g.x == 3.0 and g.y == 6.0
    assert "k" * a == "k*vec"


# ---- a generic class's overloads ----

class Shelf[T]:
    items: list[T]

    def __init__(self, items: list[T]) -> None:
        self.items = items

    @overload
    def pick(self, key: int) -> T: ...
    @overload
    def pick(self, key: str) -> int: ...
    def pick(self, key: int | str) -> T | int:
        if isinstance(key, str):
            return len(key)
        return self.items[key]

    @overload
    def __add__(self, other: Shelf[T]) -> Shelf[T]: ...
    @overload
    def __add__(self, other: int) -> int: ...
    def __add__(self, other: Shelf[T] | int) -> Shelf[T] | int:
        if isinstance(other, int):
            return len(self.items) + other
        merged: list[T] = []
        for mine in self.items:
            merged.append(mine)
        for theirs in other.items:
            merged.append(theirs)
        return Shelf(merged)


def test_generic_class() -> None:
    numbers = Shelf([10, 20, 30])
    second: int = numbers.pick(1)
    assert second == 20
    assert numbers.pick("abcd") == 4
    assert len((numbers + numbers).items) == 6
    assert numbers + 5 == 8
    words = Shelf(["a", "b"])
    assert words.pick(0) == "a"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_free_functions, test_free_functions.__name__)
    registry.add_test_method(test_promotion, test_promotion.__name__)
    registry.add_test_method(test_methods, test_methods.__name__)
    registry.add_test_method(test_value_type_dunders, test_value_type_dunders.__name__)
    registry.add_test_method(test_reference_dunders, test_reference_dunders.__name__)
    registry.add_test_method(test_generic_class, test_generic_class.__name__)
