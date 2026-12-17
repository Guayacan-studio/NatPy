from __future__ import annotations

import math
from dataclasses import dataclass

LIMIT: int = 40
TABLE: dict[str, int] = {"a": 1}


@dataclass
class Point:
    x: int
    y: int


def arithmetic(a: int = 1 + 2, last: int = 0) -> int:
    return a + last


def attribute(a: float = math.pi, last: int = 0) -> float:
    return a + last


def keyword_ctor(p: Point = Point(x=1, y=2), last: int = 0) -> int:
    return p.x + last


def computed_ctor(p: Point = Point(1 + 1, 2), last: int = 0) -> int:
    return p.x + last


def display_with_name(nums: list[int] = [LIMIT], last: int = 0) -> int:
    return nums[0] + last


def negated_name(a: int = -LIMIT, last: int = 0) -> int:
    return a + last


def subscript(a: int = TABLE["a"], last: int = 0) -> int:
    return a + last


def ternary(a: int = 1 if LIMIT > 3 else 2, last: int = 0) -> int:
    return a + last


def concatenation(tag: bytes = b"a" + b"b", last: int = 0) -> int:
    return len(tag) + last
