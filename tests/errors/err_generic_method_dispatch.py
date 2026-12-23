# natpy-test: kind=error expect=error error-stage=resolve
# summary: generic methods that cannot go through an erased virtual slot are rejected where they are declared
# expect-error: generic method 'Base.items' cannot be abstract: it returns a 'list[R]', not 'R' itself or a fixed tuple of it
# expect-error: generic method 'Base.fill' cannot be abstract: parameter 'into' is a 'list[R]', which for one 'R' does not convert to that for another
# expect-error: generic method 'Base.kw' cannot be abstract: parameter 'v' is keyword-only, '*args' or '**kwargs'
# expect-error: generic method 'Base.num' cannot be overridden: its type parameter 'N' is neither unbounded nor bounded by a plain class
# expect-error: 'Derived.pair' overrides generic method 'Base.pair' with another signature
# expect-error: 'Derived.plain' cannot override generic method 'Base.plain' without its type parameters
from __future__ import annotations

from abc import ABC, abstractmethod


class Base(ABC):
    @abstractmethod
    def items[R](self, one: R) -> list[R]: ...

    @abstractmethod
    def fill[R](self, into: list[R]) -> None: ...

    @abstractmethod
    def kw[R](self, *, v: R) -> R: ...

    def num[N: (int, float)](self, n: N) -> N:
        return n

    def pair[A, B](self, a: A, b: B) -> A:
        return a

    def plain[T](self, t: T) -> str:
        return str(t)


class Derived(Base):
    def plain(self, t: int) -> str:
        return ""

    def num[N: (int, float)](self, n: N) -> N:
        return n

    def pair[A, B](self, a: A, b: B) -> B:
        return b
