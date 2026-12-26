# natpy-test: kind=case expect=run
# summary: @__inline__ on generic functions and in generic classes, and private generators of a class and its subclass
# exercises: 04-compiler-internals/cpp-glue.md
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator

from natpy import __inline__, value_type
from test_registry import ITestRegistry


def show(*xs: object | None) -> str:
    return " ".join([str(x) for x in xs])


class G[T](ABC):
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    @__inline__
    def one(self) -> T:
        return self.v

    @__inline__
    @abstractmethod
    def two(self) -> int: ...


class H(G[int]):
    @__inline__
    def two(self) -> int:
        return self.v

    @__inline__
    def gen[U](self, u: U) -> U:
        return u


@value_type
class V[T]:
    v: T

    @__inline__
    def __init__(self, v: T) -> None:
        self.v = v

    @__inline__
    def one(self) -> T:
        return self.v


@__inline__
def f[T](x: T) -> T:
    return x


@__inline__
def g(x: int) -> int:
    return x + 1


class P:
    def __gen(self) -> Iterator[int]:
        yield 1

    def go(self) -> int:
        return sum(self.__gen())


class Q(P):
    def __gen(self) -> Iterator[int]:
        yield 2

    def go2(self) -> int:
        return sum(self.__gen())


def test_i1() -> None:
    h = H(4)
    assert show(h.one(), h.two(), h.gen("a"), V(3).one(), f(4), g(5), Q().go(), Q().go2()) == ("4 4 a 3 4 6 1 2")


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_i1, test_i1.__name__)
