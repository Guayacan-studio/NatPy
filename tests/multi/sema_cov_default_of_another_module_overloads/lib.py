from __future__ import annotations

from collections.abc import Callable
from enum import Enum
from typing import ClassVar, Final, overload

LIMIT: Final[int] = 3


class E(Enum):
    A = 1


class Thing:
    pass


class Reg:
    T: ClassVar[Thing] = Thing()


def twice(x: int) -> int:
    return x * 2


@overload
def computed(a: int, x: float = ..., n: int = ...) -> str: ...
@overload
def computed(a: str, x: object = ..., n: int = ...) -> str: ...
def computed(a: object, x: object = LIMIT * 0.5, n: int = 1) -> str:
    return f"{a} {x} {n}"


@overload
def member(a: int, y: E = ..., n: int = ...) -> str: ...
@overload
def member(a: str, y: object = ..., n: int = ...) -> str: ...
def member(a: object, y: object = E.A, n: int = 1) -> str:
    return f"{a} {n}"


@overload
def inverted(a: int, x: float = ..., n: int = ...) -> int: ...
@overload
def inverted(a: str, x: object = ..., n: int = ...) -> int: ...
def inverted(a: object, x: object = ~1, n: int = 1) -> int:
    return n


@overload
def negated(a: int, x: float = ..., n: int = ...) -> int: ...
@overload
def negated(a: str, x: object = ..., n: int = ...) -> int: ...
def negated(a: object, x: object = -LIMIT, n: int = 1) -> int:
    return n


@overload
def thing(a: int, x: Thing = ..., n: int = ...) -> int: ...
@overload
def thing(a: str, x: object = ..., n: int = ...) -> int: ...
def thing(a: object, x: object = Reg.T, n: int = 1) -> int:
    return n


@overload
def fun(a: int, x: Callable[[int], int] = ..., n: int = ...) -> int: ...
@overload
def fun(a: str, x: Callable[[bool], int] = ..., n: int = ...) -> int: ...
def fun(a: object, x: Callable[[int], int] = twice, n: int = 1) -> int:
    return n
