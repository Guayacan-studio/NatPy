# natpy-test: kind=error expect=error error-stage=check
# summary: a value that is not of the body's own type parameter cannot be returned as one, whatever its bound; a number whose
#   operators give a `float` does not satisfy a Protocol that declares an `int`; callable() does not guess
# expect-error: incompatible type: 'tuple' is not assignable to 'T'
# expect-error: incompatible type: 'Circle' is not assignable to 'T'
# expect-error: incompatible type: 'int' is not assignable to 'T'
# expect-error: its '__neg__' gives a 'float', where the Protocol declares 'int'
# expect-error: its '__truediv__' gives a 'float', where the Protocol declares 'int'
# expect-error: its '__add__' gives a 'float', where the Protocol declares 'int'
# expect-error: a class derived from 'Base' defines '__call__': test for that class with isinstance()
# expect-error: a value of type parameter 'T' may be of either kind
# expect-error: an 'object'-typed value has no generic runtime callable check
from __future__ import annotations
from typing import Protocol


class Shape:
    pass


class Circle(Shape):
    pass


class Named(Protocol):
    def name(self) -> str: ...


class Mods(Protocol):
    def __mod__(self, o: int) -> int: ...


class Divides(Protocol):
    def __truediv__(self, o: int) -> int: ...


class AddsFloats(Protocol):
    def __add__(self, o: float) -> int: ...


class MoreMods(Mods, Protocol):
    def __neg__(self) -> int: ...


def key[T: object](x: T) -> T:
    return ()


def shape[T: Shape](x: T) -> T:
    return Circle()


def named[T: Named](x: T) -> T:
    return 1


def mods[T: MoreMods](x: T) -> int:
    return x % 3


def divides[T: Divides](x: T) -> int:
    return x / 3


def adds[T: AddsFloats](x: T) -> int:
    return x + 1.5


class Base:
    pass


class Derived(Base):
    def __call__(self) -> int:
        return 1


def answers(b: Base) -> bool:
    return callable(b)


def answers_any[T](x: T) -> bool:
    return callable(x)


def answers_object(x: object) -> bool:
    return callable(x)


def __main__() -> int:
    mods(2)
    mods(2.5)
    divides(4)
    adds(1)
    return 0
