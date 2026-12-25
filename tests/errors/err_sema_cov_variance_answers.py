# natpy-test: kind=error expect=error
# summary: a conversion between instantiations is refused where a bound, a missing argument or an endless question gives no answer
# expect-error: cannot convert 'Source[T]' to 'Source[Cat]'
# expect-error: cannot convert 'Endless' to 'Sink[Endless]'
# expect-error: incompatible type: 'Callable' is not assignable to 'int'
# expect-error: argument of type 'I' (an IntEnum) cannot bind parameter 'x' of 'plain_member', declared 'Enum'
# expect-error: argument of type 'C' (an Enum) cannot bind parameter 'x' of 'int_member', declared 'IntEnum'
# expect-error: cannot compare incompatible types 'Holder[Cat]' and 'Holder[Animal]' with '=='
# expect-error: at an ever larger type argument for 'T', without end
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum, IntEnum
from typing import Callable


class Animal:
    pass


class Cat(Animal):
    pass


class Source[T](ABC):
    @abstractmethod
    def get(self) -> T: ...


class Sink[T](ABC):
    @abstractmethod
    def put(self, x: T) -> int: ...


class Endless(Sink[Sink[Endless]]):
    def put(self, x: Sink[Endless]) -> int:
        return 1


class Holder[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class C(Enum):
    A = 1


class I(IntEnum):
    A = 1


def plain_member[T: Enum](x: T) -> T:
    return x


def int_member[T: IntEnum](x: T) -> T:
    return x


def bounded[T: Animal](s: Source[T]) -> None:
    animals: Source[Animal] = s
    cats: Source[Cat] = s
    print(animals, cats)


def unlisted(a: Callable[[]]) -> None:
    n: int = a
    print(n)


def endless(x: Endless) -> None:
    s: Sink[Endless] = x
    print(s)


def compared(a: Holder[Cat], b: Holder[Animal]) -> bool:
    return a == b


class Growing[T](ABC):
    @abstractmethod
    def grow(self) -> Growing[list[T]]: ...

    @abstractmethod
    def put(self, x: list[Grown[list[T]]]) -> int: ...


class Grown[T](Growing[T]):
    def grow(self) -> Growing[list[T]]:
        return Grown[list[T]]()

    def put(self, x: list[Grown[list[T]]]) -> int:
        return len(x)


def __main__() -> int:
    plain_member(I.A)
    int_member(C.A)
    return 0
