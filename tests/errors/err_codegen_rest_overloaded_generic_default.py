# natpy-test: kind=error expect=error
# summary: a default that depends on a type parameter has one type, which overloads that give the parameter different ones do not
# expect-error: parameter 'f' takes a different type in each overload, so its default
from __future__ import annotations

from collections.abc import Callable
from typing import overload


def one(x: object) -> int:
    return 1


class Stubs[T]:
    @overload
    def m(self, a: int, f: Callable[[int], int] = ..., z: int = ...) -> str: ...
    @overload
    def m(self, a: str, f: Callable[[T], int] = ..., z: int = ...) -> str: ...
    def m(self, a: object, f: Callable[[T], int] = one, z: int = 0) -> str:
        return f"{a} {z}"


def __main__() -> int:
    return len(Stubs[str]().m(1, z=2))
