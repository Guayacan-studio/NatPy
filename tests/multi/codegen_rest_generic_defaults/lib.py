from __future__ import annotations
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final
from natpy import value_type
import other

HIDDEN: Final[int] = 6


@value_type
@dataclass
class Sized[T]:
    n: int
    m: int = 0


class K:
    @staticmethod
    def st[T](x: T) -> T:
        return x


def same[T](x: T) -> T:
    return x


def count[T](a: T, more: Iterable[T] | None = (), n: int = 1, *rest: int) -> int:
    return n if more is None else n + len(list(more))


class G[T]:
    v: T

    def __init__(self, v: T, f: Callable[[T], T] = other.first, *, z: int = 0) -> None:
        self.v = f(v)

    def m(self, s: Sized[T] = Sized(HIDDEN, HIDDEN), f: Callable[[T], T] = same, z: int = 0) -> str:
        return f"{f(self.v)} {s.n} {z}"


def fn[T](a: T, f: Callable[[T], T] = K.st, z: int = 0) -> str:
    return f"{f(a)} {z}"


def pick[T](a: T, f: Callable[[T], T] = lambda x: x, n: int = 1, *rest: int) -> str:
    return f"{f(a)} {n}"
