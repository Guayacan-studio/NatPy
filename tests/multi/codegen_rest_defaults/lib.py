from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Final

from consts import B, F, L, N, S, T, Color, Level, Tag
from natpy import value_type


@value_type
@dataclass(frozen=True)
class Num[A]:
    a: A | None
    n: float
    s: str
    t: bool
    by: bytes
    o: object
    xs: tuple[A, ...]


@value_type
class Sized[A]:
    a: A | None
    n: int

    def __init__(self, a: A | None, n: int, scale: int = 10) -> None:
        self.a = a
        self.n = n * scale


def constants(
    a: int = N, s: str = S, g: float = F, b: bytes = B, t: tuple[int, int] = T, xs: list[int] = L, z: int = 1
) -> str:
    return f"{a} {s} {g} {len(b)} {t} {xs} {z}"


def in_objects(
    n: object = N,
    m: object = -3,
    f: object = -2.5,
    s: object = S,
    text: object | None = "text",
    word: object = "word",
    b: object = b"z",
    yes: object = True,
    e: object = (),
    z: int = 1,
) -> str:
    return f"{n} {m} {f} {s} {text} {word} {b == b'z'} {yes} {e} {z}"


def in_nullables(
    s: str | None = S, g: float | None = F, xs: Sequence[int] | None = (), lv: Level | None = Level.HIGH, z: int = 1
) -> str:
    return f"{s} {g} {None if xs is None else len(xs)} {lv == 5} {z}"


def empties(it: Iterable[int] = (), some: tuple[int, ...] = (), none: tuple[()] = (), z: int = 1) -> int:
    return len(list(it)) + len(some) + len(none) + z


def members(c: Color = Color.RED, s: Tag = Tag.A, i: Level = Level.HIGH, o: object = Color.RED, z: int = 1) -> str:
    return f"{c} {s} {i + 1} {o} {z}"


def built[T](a: T, v: Num[T] = Num(None, -1, "s", False, b"q", 3, ()), w: Sized[T] = Sized(None, 4), z: int = 1) -> str:
    return f"{v.a} {v.n == -1} {v.s} {v.t} {len(v.by)} {v.o} {len(v.xs)} {w.a} {w.n} {z}"


class Box[T]:
    def m(
        self, t: T | None = None, a: int = N, v: Num[T] = Num(None, 2.5, "s", True, b"q", "o", ()), z: int = 1
    ) -> str:
        return f"{t} {a} {v.n} {v.o} {z}"

    def k(self, *, v: Sized[T] = Sized(None, -2), z: int = 1) -> int:
        return v.n + z


class Keyword:
    def m(self, *, a: int = N, s: str = S, o: object = -1, z: int = 1) -> str:
        return f"{a} {s} {o} {z}"


@dataclass
class Fields:
    a: int = -3
    o: object = -4
    s: str = "q"
    t: tuple[int, ...] = ()
    e: object = ()


class Attributes:
    k: object = -7
    w: object = ()
    s: Final[str] = "text"
    n: Final[int] = -4


def negated(f: Callable[[int], int] | None = None, k: int = -5, z: int = 1) -> int:
    return k * z if f is None else f(z)
