# natpy-test: kind=error expect=error
# summary: an override returns what its base's callers can use, and takes what they may give
# expect-error: 'Wrong.exception' overrides a method that returns 'ValueError' and cannot return 'KeyError'
# expect-error: 'Wrong.any_exception' overrides a method that returns 'Exception' and cannot return 'int'
# expect-error: 'Wrong.container' overrides a method that returns 'list[Animal]' and cannot return 'list[Cat]' -- type parameter 'T' of 'list' is invariant
# expect-error: 'Wrong.items' overrides a method that returns '_Iterable[Cat]' and cannot return '_Iterable[Animal]'
# expect-error: 'Wrong.consumer' overrides a method that returns 'Sink[Animal]' and cannot return 'Sink[Cat]'
# expect-error: 'Wrong.pair' overrides a method that returns 'tuple[int, str]' and cannot return 'list[int]'
# expect-error: 'Wrong.handler' overrides a method that returns 'Callable[[int], Cat]' and cannot return 'Callable[[int], Animal]'
# expect-error: 'Wrong.member' overrides a method that returns 'Level' and cannot return 'int'
# expect-error: 'Wrong.shape' overrides a method that returns 'Shape' and cannot return 'Animal'
# expect-error: 'Wrong.animal_class' overrides a method that returns 'type[Cat]' and cannot return 'type[Animal]'
# expect-error: 'Wrong.cat_class' overrides a method that returns 'type[Cat]' and cannot return 'type'
# expect-error: 'Wrong.number' overrides a method that returns 'int' and cannot return 'cython.int'
# expect-error: unresolved type name 'Unknown'
# expect-error: 'Wrong.text' overrides a method that returns 'str' and cannot return '_Sequence[str]'
# expect-error: 'Wrong.generator' overrides a generator method and must be a generator too (`yield from` the iterator it returns)
# expect-error: 'Wrong.never' overrides a method declared NoReturn and must be declared NoReturn too
# expect-error: 'IntOnly.get' overrides a method that returns 'T' and cannot return 'int'
# expect-error: 'TakesLess.two' overrides 'Takes.two' with an incompatible parameter 'a': 'int' is narrower than 'object'
# expect-error: 'TakesLess.options' overrides 'Takes.options' and collects '**options' as 'object', not as the base's 'int': a call through 'Takes' could not reach it
# expect-error: 'TakesLess.__call__' overrides 'Takes.__call__' and changes its keyword-only parameters, which a dunder method cannot: a call through 'Takes' could not reach it
# expect-error: 'OtherPairs.animals' overrides a method that returns 'dict[str, Animal]' and cannot return 'dict[str, Cat]'
# expect-error: 'OtherPairs.problem' overrides a method that returns 'Exception' and cannot return 'Animal'
# expect-error: 'OtherPairs.sized' overrides a method that returns 'cython.int' and cannot return 'int'
# expect-error: 'OtherPairs.animal' overrides a method that returns 'Animal' and cannot return 'T'
# expect-error: 'PointPairs.optional' overrides 'Pairs.optional' with an incompatible parameter 'a': 'Point' is narrower than 'Point | None'
from __future__ import annotations

import cython
from abc import abstractmethod
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from enum import IntEnum
from typing import NoReturn, Protocol

from natpy import value_type


@value_type
@dataclass
class Point:
    x: int


class Animal:
    pass


class Cat(Animal):
    pass


class Shape(Protocol):
    def area(self) -> int: ...


class Level(IntEnum):
    LOW = 1


class Sink[T]:
    @abstractmethod
    def put(self, value: T) -> None: ...


class Returns:
    def exception(self) -> ValueError:
        raise ValueError("base")

    def any_exception(self) -> Exception:
        raise ValueError("base")

    def container(self) -> list[Animal]:
        return []

    def items(self) -> Iterable[Cat]:
        return []

    def consumer(self) -> Sink[Animal]:
        raise ValueError("base")

    def pair(self) -> tuple[int, str]:
        return (1, "a")

    def handler(self) -> Callable[[int], Cat]:
        return lambda n: Cat()

    def member(self) -> Level:
        return Level.LOW

    def shape(self) -> Shape:
        raise ValueError("base")

    def animal_class(self) -> type[Cat]:
        return Cat

    def cat_class(self) -> type[Cat]:
        return Cat

    def number(self) -> int:
        return 1

    def unresolved(self) -> list[Animal]:
        return []

    def text(self) -> str:
        return "a"

    def generator(self) -> Iterator[int]:
        yield 1

    def never(self) -> NoReturn:
        raise ValueError("base")


class Wrong(Returns):
    def exception(self) -> KeyError:
        raise KeyError("sub")

    def any_exception(self) -> int:
        return 1

    def container(self) -> list[Cat]:
        return []

    def items(self) -> Iterable[Animal]:
        return []

    def consumer(self) -> Sink[Cat]:
        raise ValueError("sub")

    def pair(self) -> list[int]:
        return []

    def handler(self) -> Callable[[int], Animal]:
        return lambda n: Animal()

    def member(self) -> int:
        return 1

    def shape(self) -> Animal:
        return Animal()

    def animal_class(self) -> type[Animal]:
        return Animal

    def cat_class(self) -> type:
        return Cat

    def number(self) -> cython.int:
        return 1

    def unresolved(self) -> list[Unknown]:
        return []

    def __iter__(self) -> Iterator[Unknown]:
        yield 1

    def text(self) -> Sequence[str]:
        return []

    @abstractmethod
    def generator(self) -> Iterator[int]: ...

    def never(self) -> None:
        pass


class Box[T]:
    def get(self) -> T:
        raise ValueError("base")

    def described(self) -> object:
        return "base"


class IntOnly[T](Box[T]):
    def get(self) -> int:
        return 1

    def described(self) -> T:
        raise ValueError("sub")


class Takes:
    def two(self, a: object, b: object) -> int:
        return 1

    def options(self, **options: int) -> int:
        return 1

    def __call__(self, a: int, *, key: int = 1) -> int:
        return a


class TakesLess(Takes):
    def two(self, a: int, b: str) -> int:
        return 2

    def options(self, **options: object) -> int:
        return 2

    def __call__(self, a: int, *, other: int = 1, key: int = 1) -> int:
        return a


class Pairs[T]:
    def animals(self) -> dict[str, Animal]:
        return {}

    def problem(self) -> Exception:
        return ValueError("base")

    def sized(self) -> cython.int:
        return 1

    def animal(self) -> Animal:
        return Animal()

    def optional(self, a: T | None) -> int:
        return 1


class OtherPairs[U, T](Pairs[T]):
    def animals(self) -> dict[str, Cat]:
        return {}

    def problem(self) -> Animal:
        return Animal()

    def sized(self) -> int:
        return 1

    def animal(self) -> T:
        raise ValueError("sub")


class PointPairs(Pairs[Point]):
    def optional(self, a: Point) -> int:
        return a.x


def __main__() -> int:
    return 0
