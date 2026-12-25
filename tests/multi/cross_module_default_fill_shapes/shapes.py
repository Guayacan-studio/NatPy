from __future__ import annotations

from collections.abc import Collection, Sequence
from dataclasses import dataclass, field
from enum import Enum, IntEnum, StrEnum
from typing import Final

from natpy import value_type

LIMIT: int = 40


TOP: Final[int] = 6


class Level(IntEnum):
    LOW = 1
    HIGH = 2


class Unit(StrEnum):
    CM = "cm"


@value_type
@dataclass
class Pair[T]:
    first: T | None = None
    n: int = 3


class Color(Enum):
    RED = 1
    GREEN = 2


@dataclass
class Point:
    x: int
    y: int


def describe(
    tag: bytes = b"\x01z",
    name: str = "n",
    color: Color = Color.GREEN,
    neg: int = -5,
    scale: float = -1.5,
    flag: bool = True,
    limit: int = LIMIT,
    nums: list[int] = [1, 2],
    table: dict[str, int] = {"a": 1},
    tags: set[int] = {7},
    pair: tuple[int, ...] = (),
    point: Point = Point(1, 2),
    last: int = 0,
) -> str:
    return (
        tag.decode("latin-1")
        + "|" + name
        + "|" + str(color.value)
        + "|" + str(neg)
        + "|" + str(scale)
        + "|" + str(flag)
        + "|" + str(limit)
        + "|" + str(len(nums)) + str(nums[1])
        + "|" + str(table["a"])
        + "|" + str(len(tags))
        + "|" + str(len(pair))
        + "|" + str(point.x + point.y)
        + "|" + str(last)
    )


def header(magic: bytes = b"NP\x00", width: int = 2, pad: bytes = b".") -> bytes:
    return magic * width + pad


class Holder:
    label: str
    payload: bytes

    def __init__(self, label: str = "h", payload: bytes = b"\x07", count: int = 1) -> None:
        self.label = label + str(count)
        self.payload = payload * count


def spelled(
    x: int,
    top: int = TOP,
    level: Level = Level.HIGH,
    unit: Unit = Unit.CM,
    maybe: Color | None = Color.RED,
    number: object = 3,
    ratio: object = 2.5,
    flag: object = True,
    seq: Sequence[int] = (),
    some: Collection[int] | None = (),
    last: int = 0,
) -> str:
    some_text = "none" if some is None else str(len(some))
    return f"{x} {top} {level} {unit} {maybe} {number} {ratio} {flag} {len(seq)} {some_text} {last}"


def generic[T](x: T, pair: Pair[T] = Pair(None, 7), items: list[T] = [], made: list[int] = [int("4")], last: int = 1) -> int:
    items.append(x)
    return pair.n * 100 + len(items) * 10 + made[0] + last


class Box[T]:
    def fill(self, x: T, *, pair: Pair[T] = Pair(None, 7), items: list[T] = [], last: int = 1) -> int:
        items.append(x)
        return pair.n * 100 + len(items) * 10 + last

    def put(self, x: T, pair: Pair[T] = Pair(None, 7), items: list[T] = [], last: int = 1) -> int:
        items.append(x)
        return pair.n * 100 + len(items) * 10 + last


@dataclass
class Record[T]:
    x: T
    box: Pair[T] = field(default_factory=lambda: Pair(None, 9))
    xs: list[T] = field(default_factory=list)
    table: dict[str, list[T]] = field(default_factory=lambda: {"a": []})
    seq: Sequence[T] = ()
    n: int = LIMIT


# The fields it inherits are those of `Record[int]`.
@dataclass
class IntRecord(Record[int]):
    e: int = 3
    names: list[str] = field(default_factory=lambda: ["q"])
