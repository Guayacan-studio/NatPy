# natpy-test: kind=error expect=error
# summary: an override of a @__noexcept__ method is noexcept too (C++ requires it): it cannot say
#          @__noexcept__(False), an abstract one must say @__noexcept__, and a dataclass cannot synthesize a
#          dunder over such a slot
# expect-error: overrides method 'area', which is @__noexcept__ on base class 'Shape'; an override of it cannot be @__noexcept__(False)
# expect-error: overrides method 'label', which is @__noexcept__ on base class 'Labeller'; mark the abstract override @__noexcept__ too
# expect-error: would synthesize '__repr__' over a @__noexcept__ method of base class 'Labelled'
from abc import ABC, abstractmethod
from dataclasses import dataclass

from natpy import __noexcept__


class Shape:
    @__noexcept__
    def area(self) -> int:
        return 0


class Square(Shape):
    side: int

    def __init__(self, side: int) -> None:
        self.side = side

    @__noexcept__(False)
    def area(self) -> int:
        return self.side * self.side


class Labelled:
    @__noexcept__
    def __repr__(self) -> str:
        return "Labelled"


@dataclass
class Tag(Labelled):
    name: str


class Labeller(ABC):
    @abstractmethod
    @__noexcept__
    def label(self) -> int: ...


class AbstractLabeller(Labeller):
    @abstractmethod
    def label(self) -> int: ...
