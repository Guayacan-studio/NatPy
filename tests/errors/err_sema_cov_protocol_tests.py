# natpy-test: kind=error expect=error
# summary: isinstance against a Protocol names every class CPython would find by its members
# expect-error: isinstance() against 'Shown' would be False for 'First', 'Second'
# expect-error: write 'class First(Shown)', or test for the class itself
# expect-error: isinstance() against 'Measured' would be False for 'Failure', 'Metre', which have its members
# expect-error: isinstance() against 'Weighed' would be False for 'Heavy', which has its members
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from natpy import value_type


@runtime_checkable
class Sized2(Protocol):
    def size(self) -> int: ...


@runtime_checkable
class Shown(Sized2, Protocol):
    def show(self) -> str: ...


@runtime_checkable
class Measured(ABC, Protocol):
    @abstractmethod
    def measure(self) -> int: ...


@runtime_checkable
class Weighed(Protocol):
    def weigh(self) -> int: ...


class Heavy(KeyError):
    def weigh(self, unit: str) -> int:
        return 1


class First:
    def size(self) -> int:
        return 1

    def show(self, wide: bool) -> str:
        return ""


class Second:
    def size(self) -> int:
        return 1

    def show(self, wide: bool) -> str:
        return ""


@value_type
@dataclass
class Metre:
    n: int

    def measure(self) -> int:
        return 1

    def other(self) -> int:
        return 1


class Failure(Exception):
    def measure(self, unit: str) -> int:
        return 1


def tests(x: object, e: Exception, y: int | str) -> None:
    print(isinstance(x, Shown))
    print(isinstance(x, Measured))
    print(isinstance(e, Weighed))
    print(isinstance(y, Sized2))


def __main__() -> int:
    return 0
