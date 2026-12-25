from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum
from collections.abc import Callable
from typing import Final
LIM: Final[int] = 100
var: int = 5
class K:
    a: int
    def __init__(self, a: int = 1) -> None:
        self.a = a
    @staticmethod
    def make() -> int:
        return 10
    @classmethod
    def build(cls) -> int:
        return 11
    def who(self) -> str:
        return "other"
class Err(Exception):
    pass
class Color(Enum):
    RED = "o-red"
class Lv(IntEnum):
    A = 7
class Nm(StrEnum):
    A = "o-a"
class Box[T]:
    v: T
    def __init__(self, v: T) -> None:
        self.v = v
    @staticmethod
    def tag() -> str:
        return "o-box"
@dataclass
class Rec:
    x: int = 3
def f(n: int = LIM) -> int:
    return n + 1000
def g[T](x: T) -> str:
    return "o-g"
type Al = int


def plain(n: int) -> int:
    return n
