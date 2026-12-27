# An override keeps the default of the base's method: the two are compared as syntax, whatever kind of value they are.
from __future__ import annotations

import cython

ITEMS: list[int] = [1, 2]


class Base:
    def number(self, a: int = 1) -> int:
        return a

    def big(self, a: cython.ulonglong = 9223372036854775809) -> None:
        pass

    def text(self, a: bytes = b"ab") -> None:
        pass

    def part(self, a: list[int] = ITEMS[:1]) -> int:
        return len(a)


class Same(Base):
    def number(self, a: int = 1) -> int:
        return a

    def big(self, a: cython.ulonglong = 9223372036854775809) -> None:
        pass

    def text(self, a: bytes = b"ab") -> None:
        pass


class Other(Base):
    def number(self, a: int = -1) -> int:  # ERR override 'Other.number' changes the default of 'a' from the one 'Base.number' declares
        return a

    def big(self, a: cython.ulonglong = 9223372036854775810) -> None:  # ERR override 'Other.big' changes the default of 'a'
        pass

    def text(self, a: bytes = b"ac") -> None:  # ERR override 'Other.text' changes the default of 'a'
        pass

    def part(self, a: list[int] = ITEMS[1:]) -> int:  # ERR override 'Other.part' changes the default of 'a'
        return len(a)


def __main__() -> int:
    return 0
