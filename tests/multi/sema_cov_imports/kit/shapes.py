from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Final, Protocol, runtime_checkable

from natpy import value_type

SIZE: Final[int] = 7
type Numbers = Iterator[int]


@runtime_checkable
class Sized2(Protocol):
    def size(self) -> int: ...


@value_type
@dataclass
class Point:
    x: int
    y: int = 4


class Reader:
    def read(self, p: Point) -> int:
        return p.x


def default_size() -> int:
    return 9
