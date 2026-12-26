# natpy-test: kind=case expect=run
# summary: views of a covariant and a contravariant interface with overloads, noexcept slots, generators and keyword-only
#   parameters
# exercises: 03-semantics/generic-variance.md §6
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Mapping, Sequence
from typing import overload

from natpy import __noexcept__
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class An:
    def name(self) -> str:
        return "An"


class Ca(An):
    def name(self) -> str:
        return "Ca"


class Src[T](ABC):
    def __init__(self) -> None:
        pass

    @abstractmethod
    def get(self) -> T: ...
    def pair(self, a: int, *rest: int) -> T:
        return self.get()

    @__noexcept__
    @abstractmethod
    def size(self) -> int: ...
    def ov(self, k: int | str) -> T:
        return self.get()

    def items(self) -> Iterable[T]:
        return [self.get()]


class Mid[T](Src[T]):
    def ov(self, k: int | str) -> T:
        return self.get()

    def items(self) -> Iterator[T]:
        yield self.get()
        yield self.get()


class S1(Mid[Ca]):
    def get(self) -> Ca:
        return Ca()

    @__noexcept__
    def size(self) -> int:
        return 3


class Sink[T](ABC):
    @abstractmethod
    def put(self, *xs: int) -> int: ...
    @abstractmethod
    def kw(self, *, x: T, n: int = 1) -> str: ...


class K1(Sink[An]):
    def put(self, *xs: int) -> int:
        return len(xs)

    def kw(self, *, x: An, n: int = 1) -> str:
        return x.name() + str(n)


def use(s: Src[An]) -> str:
    return (
        s.get().name()
        + s.pair(1, 2, 3).name()
        + str(s.size())
        + s.ov(1).name()
        + s.ov("a").name()
        + str(len(list(s.items())))
    )


def use2(s: Mid[An]) -> str:
    return (
        s.get().name()
        + s.pair(1, 2, 3).name()
        + str(s.size())
        + s.ov(1).name()
        + s.ov("a").name()
        + str(len(list(s.items())))
    )


def use3(s: Sink[Ca]) -> str:
    return str(s.put(1, 2)) + s.kw(x=Ca()) + s.kw(x=Ca(), n=2)


def test_n3() -> None:
    assert show(use(S1()), use2(S1()), use3(K1())) == ("CaCa3CaCa2 CaCa3CaCa2 2Ca1Ca2")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_n3, test_n3.__name__)
