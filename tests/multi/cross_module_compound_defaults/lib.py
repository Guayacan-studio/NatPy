from __future__ import annotations
from dataclasses import dataclass, field
from typing import Final

K: Final[int] = 4
FLAG: bool = True
LIMIT: int = 2**30 - 1


class Base:
    pass


class Left(Base):
    pass


def f(a: int = K + 1, b: int = 2, c: list[Base] = [Left()] if FLAG else []) -> int:
    return a * 100 + b * 10 + len(c)


@dataclass
class Holder:
    tag: int = 0
    items: list[Base] = field(default_factory=lambda: [Left()] if FLAG else [])
    last: int = K * 2


def g(*, a: int = 1, b: int = LIMIT) -> int:
    return a + b


def h(a: int = LIMIT, b: int = 2) -> int:
    return a + b
