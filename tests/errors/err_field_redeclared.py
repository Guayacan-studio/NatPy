# natpy-test: kind=error expect=error
# summary: a field of a base class or a class variable declared again
# expect-error: 'Own.total' redeclares the class variable 'Counter.total' as an instance field -- a class variable is shared by every subclass and cannot be redeclared
# expect-error: 'Texts.key' redeclares 'Named.key' as 'str', but the one field both name is a 'int'
from __future__ import annotations

from typing import ClassVar


class Counter:
    total: ClassVar[int] = 1


class Own(Counter):
    total: int

    def __init__(self) -> None:
        pass


class Named:
    key: int = 1


class Texts(Named):
    key: str = "a"


def __main__() -> int:
    return 0
