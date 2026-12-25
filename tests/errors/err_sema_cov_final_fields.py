# natpy-test: kind=error expect=error
# summary: a Final field is assigned once and in '__init__' only, and other objects' fields of its name are not it
# expect-error: Final field 'f_twice' is assigned more than once in '__init__'
# expect-error: Final field 'f_augmented' is assigned more than once in '__init__'
# expect-error: cannot assign to Final field 'f_later' outside of '__init__'
# expect-error: cannot assign to Final field 'f_nested_block' outside of '__init__'
from __future__ import annotations

from typing import Final


class Other:
    a: int = 0


class Ctwice:
    f_twice: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_twice = 1
        self.f_twice = 2



class Caugmented:
    f_augmented: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_augmented = 1
        if self.c == 0:
            self.f_augmented += 1



class Clater:
    f_later: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_later = 1

    def m(self, /) -> None:
        self.c = self.f_later = 3


class Cnested_block:
    f_nested_block: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_nested_block = 1

    def m(self) -> None:
        for i in range(3):
            self.f_nested_block = i


class Cfine:
    f_fine: Final[int]
    c: int

    def __init__(self) -> None:
        self.c = 0
        self.f_fine = 1

    @staticmethod
    def make(o: Other) -> int:
        o.a = 1
        return o.a

    @staticmethod
    def zero() -> int:
        return 0

    def m(self) -> None:
        self.c = self.f_fine

        def g(self: Other, x: int) -> None:
            self.a = x

        g(Other(), 1)


def __main__() -> int:
    return 0
