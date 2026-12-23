# The open hierarchy: it knows neither its classes nor its visitors.
from __future__ import annotations

from abc import ABC, abstractmethod


class Visitor[R](ABC):
    @abstractmethod
    def leaf(self, name: str) -> R: ...

    @abstractmethod
    def node(self, kids: list[Shape]) -> R: ...


class Shape(ABC):
    @abstractmethod
    def accept[R](self, v: Visitor[R]) -> R: ...


def visit_all[R](shapes: list[Shape], v: Visitor[R]) -> list[R]:
    return [s.accept(v) for s in shapes]
