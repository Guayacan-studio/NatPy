# A module or class that defines a name twice, and decorators called without arguments (testing.md §4).
from __future__ import annotations

from typing import overload


def twice() -> int:
    return 1


def twice() -> str:  # ERR 'twice' is already defined at line 7: this definition would replace it, so remove one of them
    return "a"


class Twice:
    def m(self) -> int:
        return 1

    def m(self) -> int:  # ERR 'm' is already defined at line 16: this definition would replace it, so remove one of them
        return 2

    @property
    def n(self) -> int:
        return 1

    @n.setter
    def n(self, v: int) -> None:
        pass

    @overload
    def o(self, a: int) -> int: ...

    @overload
    def o(self, a: str) -> str: ...

    def o(self, a: object) -> object:
        return a


class Twice:  # ERR 'Twice' is already defined at line 15: this definition would replace it, so remove one of them
    pass


count: int = 1
count: int = 2  # ERR 'count' is already defined at line 44: this definition would replace it, so remove one of them


class Called:
    @property()  # ERR '@property' takes no parentheses: it is given the function itself
    def a(self) -> int:
        return 1

    @staticmethod()  # ERR '@staticmethod' takes no parentheses: it is given the function itself
    def b() -> int:
        return 1

    @overload()  # ERR '@overload' takes no parentheses: it is given the function itself
    def c(self, a: int) -> int: ...

    def c(self, a: object) -> object:
        return a


def __main__() -> int:
    return 0
