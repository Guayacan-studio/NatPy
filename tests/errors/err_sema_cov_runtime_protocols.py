# natpy-test: kind=error expect=error
# summary: isinstance() of a runtime-checkable protocol is refused where a class has its members in another shape
# expect-error: isinstance() against 'Measures' would be False for 'Defaulted', 'Fewer', 'Generic', 'KeywordOnly', 'Member', 'Nothing', 'OfClass', 'OtherName', 'OtherParameter', 'OtherResult', 'Overloaded', 'Static', 'Value', which have its members but do not derive from it: write 'class Defaulted(Measures)', or test for the class itself
# expect-error: isinstance() against 'Defaults' would be False for 'NoDefault', 'TakesDefault', which have its members but do not derive from it: write 'class NoDefault(Defaults)', or test for the class itself
# expect-error: isinstance() against 'Yields' would be False for 'ReturnsIterator', which has its members but does not derive from it: write 'class ReturnsIterator(Yields)', or test for the class itself
# expect-error: isinstance() against 'HasBase' would be False for 'TakesDefault', which has its members but does not derive from it: write 'class TakesDefault(HasBase)', or test for the class itself
# expect-error: isinstance() against 'Nothing2' would be False for 'ArithmeticError'
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from enum import Enum
from typing import Protocol, overload, runtime_checkable

from natpy import value_type


@runtime_checkable
class Measures(Protocol):
    def m(self, a: int) -> int: ...


@runtime_checkable
class Defaults(Protocol):
    def d(self, a: int = 1) -> int: ...


@runtime_checkable
class Yields(Protocol):
    def y(self) -> Iterator[int]:
        yield 1


@runtime_checkable
class HasBase(Defaults, Protocol):
    def z(self) -> int: ...


@runtime_checkable
class Nothing2(Protocol):
    pass


class Static:
    @staticmethod
    def m(a: int) -> int:
        return a


class OfClass:
    @classmethod
    def m(cls, a: int) -> int:
        return a


class Overloaded:
    @overload
    def m(self, a: int) -> int: ...
    @overload
    def m(self, a: str) -> int: ...
    def m(self, a: int | str) -> int:
        return 1


class Generic:
    def m[T](self, a: T) -> int:
        return 1


class Defaulted:
    def m(self, a: int = 1) -> int:
        return a


class KeywordOnly:
    def m(self, *, a: int) -> int:
        return a


class Nothing:
    def m(self, a: int) -> None:
        pass


class OtherResult:
    def m(self, a: int) -> str:
        return ""


class OtherParameter:
    def m(self, a: str) -> int:
        return 1


class OtherName:
    def m(self, b: int) -> int:
        return b


class Fewer:
    def m(self) -> int:
        return 1


class Same:
    def m(self, a: int) -> int:
        return a


@value_type
@dataclass
class Value:
    x: int = 0

    def m(self, a: int) -> int:
        return a


class Member(Enum):
    X = 1

    def m(self, a: int) -> int:
        return a


class TakesDefault:
    def d(self, a: int = 1) -> int:
        return a

    def z(self) -> int:
        return 1


class ReturnsIterator:
    def y(self) -> Iterator[int]:
        return iter([1])


class Generates:
    def y(self) -> Iterator[int]:
        yield 1


def measures(o: object) -> bool:
    return isinstance(o, Measures)


def defaults(o: object) -> bool:
    return isinstance(o, Defaults)


def yields(o: object) -> bool:
    return isinstance(o, Yields)


def has_base(o: object) -> bool:
    return isinstance(o, HasBase)


def nothing(o: object) -> bool:
    return isinstance(o, Nothing2)


class NoDefault:
    def d(self, a: int) -> int:
        return a


def __main__() -> int:
    return 0
