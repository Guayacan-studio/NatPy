# natpy-test: kind=error expect=error
# summary: a covariant conversion that needs a view of a class none can be made for says why
# expect-error: cannot convert 'Generating[Cat]' to 'Generating[Animal]': 'Generating' cannot get a variance view: 'Generating.items' (declared on it) is a generator method
# expect-error: cannot convert 'OverGenerating[Cat]' to 'OverGenerating[Animal]': 'OverGenerating' cannot get a variance view: 'Generating.items' (declared on a base of it) is a generator method
# expect-error: cannot convert 'Failing[Cat]' to 'Failing[Animal]': 'Failing' cannot get a variance view: 'Failing.items' (declared on it) is a generator method
# expect-error: cannot convert 'Converting[Cat]' to 'Converting[Animal]': 'Converting' cannot get a variance view: 'Converting.convert' is a generic method its subclasses override
# expect-error: cannot convert 'Spreading[Cat]' to 'Spreading[Animal]': 'Spreading' cannot get a variance view: 'Spreading.put' (declared on it) has a `**kwargs` parameter
# expect-error: cannot convert 'OverSpreading[Cat]' to 'OverSpreading[Animal]': 'OverSpreading' cannot get a variance view: 'Spreading.put' (declared on a base of it) has a `**kwargs` parameter
# expect-error: cannot convert 'Opaque[Cat]' to 'Opaque[Animal]': 'Opaque' cannot get a variance view: 'Opaque' (itself) has an opaque @__cpp_include__ base
# expect-error: cannot convert 'OverOpaque[Cat]' to 'OverOpaque[Animal]': 'OverOpaque' cannot get a variance view: 'Opaque' (a base of it) has an opaque @__cpp_include__ base
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator

from natpy import __cpp_include__


class Animal:
    pass


class Cat(Animal):
    pass


class Generating[T](ABC):
    def items(self) -> Iterator[T]:
        yield self.one()

    @abstractmethod
    def one(self) -> T: ...


class OverGenerating[T](Generating[T]):
    @abstractmethod
    def two(self) -> T: ...


class Failing[T](ABC, Exception):
    def items(self) -> Iterator[T]:
        yield self.one()

    @abstractmethod
    def one(self) -> T: ...


class Converting[T](ABC):
    @abstractmethod
    def get(self) -> T: ...

    @abstractmethod
    def convert[U](self, u: U) -> U: ...


class Spreading[T](ABC):
    @abstractmethod
    def put(self, **kw: int) -> T: ...


class OverSpreading[T](Spreading[T]):
    @abstractmethod
    def get(self) -> T: ...


@__cpp_include__("<vector>")
class Opaque[T](ABC):
    @abstractmethod
    def get(self) -> T: ...


class OverOpaque[T](Opaque[T]):
    @abstractmethod
    def two(self) -> T: ...


def widen(a: Generating[Cat], b: OverGenerating[Cat], c: Failing[Cat], d: Converting[Cat], e: Spreading[Cat], f: OverSpreading[Cat], g: Opaque[Cat], h: OverOpaque[Cat]) -> None:
    a2: Generating[Animal] = a
    b2: OverGenerating[Animal] = b
    c2: Failing[Animal] = c
    d2: Converting[Animal] = d
    e2: Spreading[Animal] = e
    f2: OverSpreading[Animal] = f
    g2: Opaque[Animal] = g
    h2: OverOpaque[Animal] = h
    print(a2, b2, c2, d2, e2, f2, g2, h2)


def __main__() -> int:
    return 0
