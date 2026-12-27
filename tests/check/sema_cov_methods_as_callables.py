# Methods and attributes that no `Callable` slot takes: each line's exact diagnostics (testing.md §4).
from __future__ import annotations

from enum import Enum
from typing import Callable


class OfColor(Enum):
    ONE = 1


class Statics:
    @staticmethod
    def same[T](x: T) -> T:
        return x


def member_attribute_as_callable() -> None:
    f: Callable[[int], int] = OfColor.ONE.missing  # ERR 'OfColor' object has no attribute 'missing'


def generic_static_in_display[T](a: T) -> None:
    fs: list[Callable[[T], T]] = [Statics.same]  # ERR cannot convert 'Callable[[T], T]' to 'Callable[[T], T]'


def __main__() -> int:
    return 0
