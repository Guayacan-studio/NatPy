# natpy-test: kind=error expect=error error-stage=check
# summary: a `-> None` override fits only a base method whose result may be None, and a value-returning override does
#   not fit a `-> None` one; over a generic base the override keeps the base's own return type
# expect-error: override 'Quiet.size' returns None where 'Shape.size' returns 'int'
# expect-error: override 'Quiet.reset' returns a value where 'Shape.reset' returns None
# expect-error: override 'Quiet.close' returns a value where 'Shape.close' returns None
# expect-error: override 'Quiet.name' returns None where 'Shape.name' returns 'str'
# expect-error: override 'Quiet.area' is declared to never return where 'Shape.area' returns 'int'
# expect-error: override 'Empty.first' is declared '-> None' over 'Bag.first'
from __future__ import annotations

from collections.abc import Iterator
from typing import NoReturn


class Shape:
    def area(self) -> int:
        return 1

    def size(self) -> int:
        return 1

    def reset(self) -> None:
        pass

    def close(self) -> None:
        pass

    @property
    def name(self) -> str:
        return "shape"


class Quiet(Shape):
    def area(self) -> NoReturn:
        raise ValueError("no area")

    def size(self) -> None:
        pass

    def reset(self) -> int:
        return 1

    def close(self) -> Iterator[int]:
        yield 1

    @property
    def name(self) -> None:
        pass


class Bag[T]:
    def first(self) -> T | None:
        return None


class Empty(Bag[int]):
    def first(self) -> None:
        pass


def __main__() -> int:
    return Quiet().reset()
