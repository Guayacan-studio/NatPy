# natpy-test: kind=error expect=error
# summary: a call cannot fill in a function or a class that a parameter of a generic function defaults to: how it is wrapped depends on
#   the type parameters
# expect-error: the default of parameter 'f' depends on a type parameter and is too complex to be filled in at this call
# expect-error: the default of parameter 'g' depends on a type parameter and is too complex to be filled in at this call
# expect-error: the default of parameter 'h' depends on a type parameter and is too complex to be filled in at this call
from __future__ import annotations

from collections.abc import Callable

class Box[T]:
    def __init__(self, v: T) -> None:
        pass


def same[T](x: T) -> T:
    return x


def function[T](a: T, f: Callable[[T], T] = same, z: int = 1) -> int:
    return z


def of_class[T](a: T, g: Callable[[T], Box[T]] = Box, z: int = 1) -> int:
    return z


def builtin[T](a: T, h: Callable[[T], None] = print, z: int = 1) -> int:
    return z


def __main__() -> int:
    return function(1, z=2) + of_class(1, z=2) + builtin(1, z=2)
