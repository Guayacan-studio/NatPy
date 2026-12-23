# natpy-test: kind=error expect=error error-stage=resolve
# summary: a generic class cannot narrow the return type of a method it overrides, whether or not that type has
#   arguments of its own
# expect-error: 'Copies.one' cannot narrow the return type 'Shape' of the method it overrides to 'Square'
# expect-error: 'Copies.all' cannot narrow the return type '_Iterable[T]' of the method it overrides to 'list[T]'
from __future__ import annotations

from collections.abc import Iterable


class Shape:
    pass


class Square(Shape):
    pass


class Source[T]:
    def one(self) -> Shape:
        return Shape()

    def all(self) -> Iterable[T]:
        return []


class Copies[T](Source[T]):
    def one(self) -> Square:
        return Square()

    def all(self) -> list[T]:
        return []


def __main__() -> int:
    return len(Copies[int]().all())
