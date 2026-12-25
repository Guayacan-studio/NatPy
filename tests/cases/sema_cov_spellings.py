# natpy-test: kind=case expect=run
# summary: the typing and enum names the compiler itself gives a meaning, through their modules and under other names
# exercises: 03-semantics/modules.md, 01-type-system/value-vs-reference.md
from __future__ import annotations

import collections.abc
import enum
import typing
from enum import Enum as Base, auto as number
from typing import Callable as Cb, ClassVar as CV, Final as Fin, NoReturn as NR, Optional as Opt, Protocol as Pr

from test_registry import ITestRegistry


class Color(enum.Enum):
    RED = enum.auto()
    BLUE = enum.auto()


class Shade(Base):
    DARK = number()


class Level(enum.IntEnum):
    TOP = 4


class Named(enum.StrEnum):
    Loud = enum.auto()


class Speaks(typing.Protocol):
    def speak(self) -> int: ...


class Walks(Pr):
    def walk(self) -> int: ...


class Dog(Speaks, Walks):
    legs: typing.ClassVar[int] = 4
    tails: CV[int] = 1
    age: typing.Final[int] = 5
    size: Fin = 6

    def speak(self) -> int:
        return 7

    def walk(self) -> int:
        return 8


LIMIT: typing.Final[int] = 9


def fails() -> NR:
    raise ValueError("a")


def fails_too() -> typing.Never:
    raise ValueError("b")


def positive(x: int) -> int:
    if x > 0:
        return x
    fails()


def negative(x: int) -> int:
    if x < 0:
        return x
    fails_too()


def calls(f: Cb[[int], int], g: typing.Callable[[int], int], h: collections.abc.Callable[[int], int]) -> int:
    return f(1) + g(2) + h(3)


def sums(x: Opt[int], y: typing.Optional[int]) -> int:
    return 0 if x is None or y is None else x + y


def test_enums() -> None:
    assert Color.BLUE.value == 2 and Shade.DARK.value == 1 and Level.TOP + 1 == 5 and Named.Loud == "loud"


def test_classes() -> None:
    s: Speaks = Dog()
    w: Walks = Dog()
    assert s.speak() + w.walk() == 15
    assert Dog.legs + Dog.tails + Dog().age + Dog().size + LIMIT == 25


def test_signatures() -> None:
    assert positive(3) == 3 and negative(-3) == -3
    assert calls(lambda x: x, lambda x: x, lambda x: x) == 6
    assert sums(1, 2) == 3 and sums(None, 2) == 0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_enums, test_enums.__name__)
    registry.add_test_method(test_classes, test_classes.__name__)
    registry.add_test_method(test_signatures, test_signatures.__name__)
