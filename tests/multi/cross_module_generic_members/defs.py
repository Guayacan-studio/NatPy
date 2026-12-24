# Generics the entry module instantiates with classes of its own.
from __future__ import annotations
from typing import Protocol


class CycleError[N](Exception):
    nodes: list[N]

    def __init__(self, nodes: list[N]) -> None:
        super().__init__("cycle")
        self.nodes = nodes


class Keyed(Protocol):
    @property
    def key(self) -> str: ...


class Comp:
    e: int = 0


class Store[C: Comp]:
    n: int = 3

    def lists(self) -> Store[C]:
        return Store()


class P[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    def many(self) -> P[list[T]]:
        return P([self.v])

    def __rshift__[B](self, o: P[B]) -> P[tuple[T, B]]:
        return P((self.v, o.v))


def read[T: Keyed](x: T) -> str:
    return x.key
