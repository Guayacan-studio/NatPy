# The declaring module: every kind of symbol a module-qualified reference can name.
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum, IntEnum

LIMIT: int = 7


class Box[T]:
    v: T

    def __init__(self, v: T) -> None:
        self.v = v


class Base:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n

    def get(self) -> int:
        return self.n

    @staticmethod
    def make(n: int) -> int:
        return n + 100

    @classmethod
    def build(cls, n: int) -> int:
        return n + 200


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Twin:
    a: int

    def __init__(self) -> None:
        self.a = 1


class Err(Exception):
    pass


class Color(Enum):
    RED = 1
    BLUE = 2


@dataclass
class Pt:
    x: int
    y: int = 0


def helper(n: int) -> int:
    return n * 3
