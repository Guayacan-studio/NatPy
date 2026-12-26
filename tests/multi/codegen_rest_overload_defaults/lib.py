from __future__ import annotations
from collections.abc import Callable, Sequence
from enum import Enum
from typing import ClassVar, Final, Protocol, overload, runtime_checkable
from natpy import value_type

LIMIT: Final[int] = 3


class E(Enum):
    A = 1


class Thing:
    def __repr__(self) -> str:
        return "thing"


class Reg:
    T: ClassVar[Thing] = Thing()


def one(x: object) -> int:
    return 1


def twice(x: int) -> int:
    return x * 2


@overload
def seq(a: int, xs: Sequence[int] = ..., z: int = ...) -> str: ...
@overload
def seq(a: str, xs: Sequence[str] | None = ..., z: int = ...) -> str: ...
def seq(a: object, xs: object | None = (), z: int = 0) -> str:
    return f"{a} {xs is None} {z}"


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
    return f"{a} {y} {n}"


@overload
def negated(a: int, x: float = ..., n: int = ...) -> str: ...
@overload
def negated(a: str, x: object = ..., n: int = ...) -> str: ...
def negated(a: object, x: object = -LIMIT, n: int = 1) -> str:
    return f"{a} {n}"


@overload
def thing(a: int, x: Thing = ..., n: int = ...) -> str: ...
@overload
def thing(a: str, x: object = ..., n: int = ...) -> str: ...
def thing(a: object, x: object = Reg.T, n: int = 1) -> str:
    return f"{a} {x} {n}"


@overload
def fun(a: int, x: Callable[[int], int] = ..., n: int = ...) -> str: ...
@overload
def fun(a: str, x: Callable[[bool], int] = ..., n: int = ...) -> str: ...
def fun(a: object, x: Callable[[bool], int] = twice, n: int = 1) -> str:
    return f"{a} {x(True)} {n}"


def fresh() -> list[int]:
    print("fresh")
    return [1]


@overload
def once(a: int, xs: list[int] = ..., n: int = ...) -> str: ...
@overload
def once(a: str, xs: list[int] = ..., n: int = ...) -> str: ...
def once(a: object, xs: object = fresh(), n: int = 1) -> str:
    return f"{a} {xs} {n}"


class Stubs[T]:
    @overload
    def m(self, a: int, xs: Sequence[int] = ..., z: int = ...) -> str: ...
    @overload
    def m(self, a: str, xs: Sequence[T] | None = ..., z: int = ...) -> str: ...
    def m(self, a: object, xs: object | None = (), z: int = 0) -> str:
        return f"{a} {xs is None} {z}"

    @overload
    def c(self, a: int, f: Callable[[int], int] = ..., z: int = ...) -> str: ...
    @overload
    def c(self, a: str, f: Callable[[T], int] = ..., z: int = ...) -> str: ...
    def c(self, a: object, f: Callable[[int], int] = one, z: int = 0) -> str:
        return f"{a} {z}"


@value_type
class Opt:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


@runtime_checkable
class HasM(Protocol):
    def m(self, a: int = 1, o: Opt = Opt(4), z: int = 0) -> int: ...
class Impl(HasM):
    def m(self, a: int = 1, o: Opt = Opt(4), z: int = 0) -> int:
        return a + o.n + z
