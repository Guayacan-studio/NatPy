from __future__ import annotations
from collections.abc import Callable
from enum import Enum, IntEnum
from typing import Final
import conf
from conf import SCALE, Mode


class Color(Enum):
    RED = "red"
    BLUE = "blue"


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Config:
    RATE: Final[float] = 1.5
    NAME: Final[str] = "cfg"


LIMIT: Final[int] = 7


def double(x: int) -> int:
    return x * 2


def apply(f: Callable[[int], int] = double, n: int = 4) -> int:
    return f(n)


def lam(f: Callable[[int], int] = lambda v: v + 1, n: int = 4) -> int:
    return f(n)


def tree(a: int = 2 * 3, b: str = "a" + "b", c: bool = 1 < 2, d: int = 5 if LIMIT > 3 else 6, e: bool = True and False) -> str:
    return f"{a} {b} {c} {d} {e}"


def attrs(r: float = Config.RATE, s: str = Config.NAME, c: Color = Color.BLUE, l: Level = Level.HIGH, o: Color | None = Color.RED) -> str:
    return f"{r} {s} {c.value} {int(l)} {o is None}"


def far(m: Mode = Mode.FAST, m2: conf.Mode = conf.Mode.SLOW, k: int = SCALE, k2: int = conf.SCALE, neg: int = -LIMIT, w: int = LIMIT * 2) -> str:
    return f"{m.value} {m2.value} {k} {k2} {neg} {w}"


def boxed(o: object = "s", p: object = 1.5, q: object = Color.RED, r: object | None = LIMIT) -> str:
    return f"{o} {p} {q} {r}"


def kw(*, f: Callable[[int], int] = double, a: int = 2 * 5, c: Color = Color.RED) -> str:
    return f"{f(a)} {c.value}"


class Widget:
    f: Callable[[int], int]
    z: int

    def __init__(self, c: Color = Color.RED, f: Callable[[int], int] = double, z: int = 1 << 4) -> None:
        self.f = f
        self.z = z

    def go(self, t: type[Config] = Config, g: Callable[[int], int] = double) -> int:
        return self.f(self.z) + g(1)
