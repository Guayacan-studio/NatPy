# natpy-test: kind=error expect=error
# summary: members a class body cannot declare, over bases and decorators of every kind
# expect-error: 'Statics.__new__' would never be called
# expect-error: @overload of 'h' is not supported: @__inline__ goes on the implementation
# expect-error: @overload of 'g' is not supported: @__inline__ goes on the implementation
# expect-error: 'B' in the body of class 'Body' is not supported
# expect-error: '__slots__' in the body of class 'Body' is not supported
# expect-error: class 'Failing' defines '__next__' without '__value__'
# expect-error: the instance method 'one' of class 'Mixed' replaces the static method 'one' of base class 'Statics'
# expect-error: parameter 'x' of method 'Kinds.plain' cannot be annotated 'Enum'
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import final, overload

from natpy import __inline__, value_type


class Color(Enum):
    RED = 1


@__inline__
@overload
def g(x: int) -> int: ...
@overload
def g(x: str) -> str: ...
def g(x: int | str) -> int | str:
    return x


class Inline:
    @__inline__
    @overload
    def h(self, x: int) -> int: ...
    @overload
    def h(self, x: str) -> str: ...
    def h(self, x: int | str) -> int | str:
        return x

    @__inline__
    def generic[T](self, x: T) -> T:
        return x


SLOTS: tuple[str, str] = ("a", "b")


class Body:
    B = lambda x: x
    __slots__ = SLOTS


class Failing(Exception):
    def __next__(self) -> bool:
        return True


class Statics:
    @staticmethod
    def one() -> int:
        return 1

    def __new__(cls) -> Statics: ...


class Mixed(Statics):
    def one(self) -> int:
        return 2

    @staticmethod
    def __new__() -> Mixed: ...


@value_type
@dataclass
class Value:
    x: int

    @staticmethod
    def one() -> int:
        return 1


class OverValue(Value):
    def one(self) -> int:
        return 2


class Kinds:
    @staticmethod
    def of(x: Enum) -> str:
        return x.name

    @classmethod
    def made(cls, x: Enum) -> str:
        return x.name

    def plain(self, x: Enum) -> str:
        return x.name


@final
class Sealed:
    def of(self, x: Enum) -> str:
        return x.name


def __main__() -> int:
    return 0
