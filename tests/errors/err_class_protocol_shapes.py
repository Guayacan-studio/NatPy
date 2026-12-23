# natpy-test: kind=error expect=error error-stage=resolve
# summary: class shapes whose C++ slots cannot meet: a non-generator over a generator, an abstract method met by an
#   unrelated base, an iterator without `__value__`, a generic class narrowing a return type
# expect-error: 'Listed.items' overrides a generator method and must be a generator too
# expect-error: class 'Both' takes the abstract method 'draw' of 'Shape' from 'Mixin'
# expect-error: class 'Count' defines '__next__' without '__value__'
# expect-error: 'Mid.get' cannot narrow the return type 'object' of the method it overrides to 'str'
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator


class Source:
    def items(self) -> Iterator[int]:
        yield 1

    def get(self) -> object:
        return 1


class Listed(Source):
    def items(self) -> Iterator[int]:
        return iter([1])


class Mid[T](Source):
    def get(self) -> str:
        return "a"


class Shape(ABC):
    @abstractmethod
    def draw(self) -> str: ...


class Mixin:
    def draw(self) -> str:
        return "mixin"


class Both(Mixin, Shape):
    pass


class Count:
    n: int

    def __init__(self) -> None:
        self.n = 0

    def __iter__(self) -> Count:
        return self

    def __next__(self) -> int:
        self.n += 1
        return self.n


def __main__() -> int:
    return 0
