# natpy-test: kind=error expect=error error-stage=check
# summary: a method of a protocol or an abstract method that does something is no stub: it must return its value
# expect-error: missing return statement: 'size' can reach the end of its body
# expect-error: missing return statement: 'area' can reach the end of its body
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Protocol


class Sized(Protocol):
    def size(self) -> int:
        print("no value")

    def fine(self) -> int: ...


class Shape(ABC):
    @abstractmethod
    def area(self) -> int:
        print("no value")

    @abstractmethod
    def fine(self) -> int:
        """Only declared."""


def __main__() -> int:
    return 0
