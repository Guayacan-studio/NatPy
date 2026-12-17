from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

LIMIT: int = 40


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
