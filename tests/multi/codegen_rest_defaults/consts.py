from __future__ import annotations

from enum import Enum, IntEnum, StrEnum
from typing import Final

S: Final[str] = "s"
N: Final[int] = 7
F: Final[float] = 1.5
B: Final[bytes] = b"xy"
T: Final[tuple[int, int]] = (1, 2)
L: Final[list[int]] = [1]


class Color(Enum):
    RED = 1


class Tag(StrEnum):
    A = "a"


class Level(IntEnum):
    HIGH = 5
