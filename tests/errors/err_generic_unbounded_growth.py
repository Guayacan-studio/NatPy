# natpy-test: kind=error expect=error error-stage=check
# summary: generics that reach themselves at ever larger type arguments, which no finite set of C++ instantiations covers
# expect-error: 'P[list[T]]' here is instantiated from 'P' at an ever larger type argument for 'T', without end
# expect-error: 'Tree[tuple[T, T]]' here is instantiated from 'Tree' at an ever larger type argument for 'T', without end
# expect-error: 'Shape.accept' here is instantiated from 'Leaf.accept' at an ever larger type argument for 'R', without end
# expect-error: 'grow' here is instantiated from 'grow' at an ever larger type argument for 'T', without end
# expect-error: '@final' on 'boxed_size' compiles it only for the types it is called on
from __future__ import annotations

from abc import ABC, abstractmethod


class P[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def depth(self, n: int) -> int:
        return n if n > 3 else P([self.v]).depth(n + 1)


class Tree[T]:
    rest: Tree[tuple[T, T]] | None = None


class Q[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def boxed_size(self) -> int:
        q = Q([self.v])
        return len(q.v)


def grow[T](x: T, n: int) -> int:
    return n if n > 3 else grow([x], n + 1)


class Shape(ABC):
    @abstractmethod
    def accept[R](self, v: R, n: int) -> R: ...


class Leaf(Shape):
    other: Shape | None = None

    def accept[R](self, v: R, n: int) -> R:
        if self.other is not None:
            self.other.accept([v], n)
        return v
