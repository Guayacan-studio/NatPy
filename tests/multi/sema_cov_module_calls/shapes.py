# What `main` calls through the module and through names imported from it.
from __future__ import annotations

from functools import lru_cache
from typing import Callable


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v

    @staticmethod
    def zero() -> int:
        return 0

    @classmethod
    def make(cls, v: T) -> Box[T]:
        return cls(v)


class Named:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name

    @lru_cache(maxsize=None)
    def twice(self) -> str:
        return self.name + self.name


def add(a: int, b: int) -> int:
    return a + b


def first[T](items: list[T]) -> T:
    return items[0]


@lru_cache(maxsize=None)
def cube(n: int) -> int:
    return n * n * n


table: dict[str, Callable[[int, int], int]] = {"add": add}
handler: Callable[[int, int], int] = add
classes: list[type[Named]] = [Named]
