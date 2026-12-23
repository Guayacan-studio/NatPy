from __future__ import annotations
from dataclasses import dataclass


class Store[K, V]:
    data: dict[K, V]

    def __init__(self) -> None:
        self.data = {}

    def put(self, k: K, v: V) -> int:
        self.data[k] = v
        return len(self.data)

    @staticmethod
    def of[A](a: A) -> list[A]:
        return [a]


class Named:
    name: str = "n"


class Node[T: Named]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Err[T](Exception):
    pass


@dataclass
class Pair[A, B]:
    a: A
    b: B


type May[T] = T | None
type Tab[T] = dict[str, list[tuple[T, str]]]
type Al = dict[str, Pair[int, str]]
type Rows[T] = list[Pair[str, T]]


def first[T](xs: list[T]) -> T:
    return xs[0]
